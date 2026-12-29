"""Attendance triggers for the existing Journey API; no separate trip records.

One private JSON context lives on Employee Checkin. All journey writes use
sync.store_journey, including check-out. This module exposes no HTTP methods.
"""
import json
import math
from datetime import datetime, timezone

import pytz

import frappe
from frappe.utils import get_datetime, now_datetime

from netranext_client.netranext.utils.logger import tenant_bench_logger

CONTEXT_FIELD = 'custom_netra_trip_context'
REASON = 'Attendance-Based Automatic Start'


RESTART_MESSAGE = 'Please check out and check in again to start your attendance-based trip.'


class ActiveTripConflict(Exception):
    """A different manual/scheduled Journey is already in progress.

    Permanent condition for this check-in: unlike a transient creation
    failure it must not be retried by later state refreshes (which would
    silently start a backdated automatic trip once the other trip ends).
    """


def enabled():
    return bool(int(frappe.db.get_single_value('NetraNext Settings', 'enable_auto_attendance_trip_tracking') or 0))


def unpack(value):
    return json.loads(value) if isinstance(value, str) and value else (value or {})


def system_zone():
    """The site's time zone via pytz (a Frappe dependency with its own
    database). The stdlib zoneinfo needs OS/`tzdata` data and raised
    ZoneInfoNotFoundError for legacy names such as 'Asia/Calcutta' on
    current Ubuntu, which made every check-in hook fail."""
    return pytz.timezone(frappe.utils.get_system_timezone() or 'UTC')


def _aware(dt):
    return system_zone().localize(dt) if dt.tzinfo is None else dt


def epoch_ms(value):
    return _aware(get_datetime(value)).timestamp() * 1000


def iso_utc(ms):
    """Epoch ms -> '2026-11-11T05:09:29.000Z', the format the app syncs."""
    return datetime.fromtimestamp(float(ms) / 1000, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.') + \
        f"{int(float(ms)) % 1000:03d}Z"


def local_time(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).astimezone(system_zone()).replace(tzinfo=None)


def lock_employee(employee):
    frappe.db.sql('SELECT name FROM `tabEmployee` WHERE name=%s FOR UPDATE', employee)


def latest(employee, checkin_id=None):
    filters = {'employee': employee, 'log_type': 'IN', CONTEXT_FIELD: ['is', 'set']}
    if checkin_id:
        filters['name'] = checkin_id
    rows = frappe.get_all('Employee Checkin', filters=filters,
                          fields=['name', CONTEXT_FIELD], order_by='time desc, creation desc', limit=1)
    if not rows:
        return None, {}
    return rows[0].name, unpack(rows[0].get(CONTEXT_FIELD))


def save(checkin_id, context):
    frappe.db.set_value('Employee Checkin', checkin_id, CONTEXT_FIELD,
                        json.dumps(context, default=str), update_modified=False)


def payload(checkin_id, context):
    # Photos remain attached files; the dashboard only needs their status.
    result = {k: v for k, v in dict(context, checkin_id=checkin_id, enabled=enabled()).items()
              if k not in ('start_photo', 'late_start_photo', 'end_photo')}
    # The tenant switch is live: turning Enable Odometer Reading off hides
    # the dashboard odometer options for already-open sessions too.
    result['odometer_required'] = bool(context.get('odometer_required')) and bool(
        int(frappe.db.get_single_value('NetraNext Settings', 'enable_odometer_reading') or 0))
    result['late_start_photo_received'] = bool(context.get('late_start_photo'))
    # End evidence status for the dashboard: captured at any time (before or
    # after check-out), or knowingly skipped by the employee at check-out.
    result['end_photo_captured'] = bool(context.get('end_photo'))
    result['end_photo_waived'] = bool(context.get('end_photo_waived'))
    if context.get('start_conflict') and not context.get('started_at') and not context.get('closed'):
        # The other trip blocked this check-in's automatic trip for good. Once
        # it has ended, say what to do next; the trip itself still only starts
        # at the next check-in (never retroactively, never two active trips).
        busy = frappe.db.exists('NetraNext Journey',
                                {'employee': context.get('employee'), 'status': 'In Progress'})
        result['start_conflict_cleared'] = not busy
        if not busy:
            result['start_error'] = RESTART_MESSAGE
    receipt = context.get('start_reminder') or {}
    # Phones reconcile their persisted receipt after restarts/reinstalls
    # from this summary alone; claim identifiers stay server-side.
    result['start_reminder_claimed'] = bool(receipt.get('claimed'))
    # Shift-end countdown / snooze / automatic end (attendance_trip_end).
    from netranext_client.netranext.utils import attendance_trip_end
    result['trip_end'] = attendance_trip_end.summary(context)
    auto = context.get('auto_ended') or {}
    result['auto_ended'] = bool(auto)
    result['end_reason'] = auto.get('reason')
    for key in ('started_at', 'end_time'):
        if result.get(key):
            result[key] = _aware(get_datetime(result[key])).isoformat()
    return result


def _write_journey(checkin_id, context, initial=False):
    """Use the same Journey persistence as manual start, sync and end."""
    from netranext_client.netranext.apis.v1.sync import store_journey
    data = dict(employee_id=context['employee'], user_id=context.get('user_id'),
        journey_id=context['journey_id'], attendance_checkin=checkin_id,
        tracking_source='attendance_auto', start_time=context['started_at'],
        # Mandatory on NetraNext Journey (the hub sets it for manual trips).
        # Without it every automatic start failed with MandatoryError.
        journey_name=f"Attendance Trip {str(context['started_at'])[:16]}",
        status='Completed' if ended(context) else 'In Progress')
    if initial:
        point = context['anchor']
        # Same point shape as app-synced routes: ISO-8601 UTC timestamp, not
        # the context's epoch-ms number (desk pages format it as a string).
        start = dict(point, label='Start', timestamp=iso_utc(point['timestamp']))
        data.update(start_location=f"{point['latitude']}, {point['longitude']}",
                    raw_gps_data=json.dumps([start]))
    if ended(context):
        data['end_time'] = context['end_time']
        point = context.get('end_point') or {}
        if point.get('latitude') is not None and point.get('longitude') is not None:
            data['end_location'] = f"{point['latitude']}, {point['longitude']}"
    if context.get('auto_ended'):
        # Record why and when the trip ended on the Journey itself.
        existing = frappe.db.get_value('NetraNext Journey',
            {'employee': context['employee'], 'flutter_journey_id': context['journey_id']}, 'metadata')
        try:
            metadata = unpack(existing)
        except ValueError:
            metadata = {}
        metadata = metadata if isinstance(metadata, dict) else {}
        metadata['attendance'] = dict(metadata.get('attendance') or {}, **end_metadata(context))
        data['metadata'] = json.dumps(metadata)
    result = store_journey(data)
    if result.get('status') != 'success':
        frappe.throw(result.get('message') or 'Unable to save attendance-linked journey.')


def ended(context):
    """The session's trip is over: checked out, or ended automatically
    after the shift-end countdown (attendance itself stays open then)."""
    return bool(context.get('closed') or context.get('auto_ended'))


def end_metadata(context):
    auto = context.get('auto_ended') or {}
    if not auto:
        return {}
    return dict(end_reason=auto.get('reason'), auto_ended_at=auto.get('at'),
                auto_end_executed_at=auto.get('executed_at'),
                snooze_count=(context.get('trip_end') or {}).get('snooze_count', 0))


def _ensure_started(checkin_id, context):
    """Idempotent check-in trigger, with no departure or movement gate."""
    if context.get('closed'):
        return
    existing = frappe.db.get_value('NetraNext Journey',
        {'employee': context['employee'], 'flutter_journey_id': context['journey_id']}, 'name')
    if existing:
        return  # A replay must not replace an existing route or start time.
    if not enabled():
        return
    conflict = frappe.db.get_value('NetraNext Journey',
        {'employee': context['employee'], 'status': 'In Progress'}, 'name')
    if conflict:
        raise ActiveTripConflict('Another trip is already in progress. End it before starting an attendance trip.')
    point = context['anchor']
    if point.get('latitude') is None or point.get('longitude') is None:
        frappe.throw('Attendance check-in has no location.')
    # Always use the saved check-in instant, even when recovering a failed
    # start or a session created by the former movement-monitor version.
    context.update(started_at=str(local_time(float(point['timestamp']))), start_point=point)
    context.pop('start_error', None)
    save(checkin_id, context)
    try:
        _write_journey(checkin_id, context, initial=True)
    except Exception:
        context.pop('started_at', None)
        context.pop('start_point', None)
        raise


def _try_start(checkin_id, context):
    try:
        _ensure_started(checkin_id, context)
    except ActiveTripConflict as exc:
        # Permanent for this check-in: keep the error visible, but never let
        # a later state refresh silently start a backdated automatic trip
        # once the conflicting manual/scheduled trip ends.
        context['start_error'] = str(exc)
        context['start_conflict'] = True
        frappe.log_error(frappe.get_traceback(), 'Attendance Journey Start')
        save(checkin_id, context)
    except Exception as exc:
        context['start_error'] = str(exc)
        frappe.log_error(frappe.get_traceback(), 'Attendance Journey Start')
        save(checkin_id, context)


def _skipped(reason):
    """Marker the caller turns into an `attendance_tracking_skipped` response
    field: the app can then tell 'trip deliberately not started (reason)'
    apart from 'payload never arrived', instead of showing silent nothing."""
    return dict(skipped=reason)


def handle_checkin_stored(data, checkin_id):
    employee = data['employee_id']
    lock_employee(employee)
    checkin = frappe.get_doc('Employee Checkin', checkin_id)
    previous_id, previous = latest(employee)
    if previous_id and previous_id != checkin_id:
        # Whatever this check-in starts, a check-out the previous session
        # missed - or forgot, on an earlier day - ends that session first.
        _reconcile_open(previous_id, previous, next_checkin=checkin)
    if not enabled():
        tenant_bench_logger.info(
            f"Attendance trip skipped at check-in {checkin_id}: tracking disabled in NetraNext Settings",
            "ATTENDANCE_TRIP")
        return _skipped('feature_disabled')
    if previous_id and previous_id != checkin_id and previous and not previous.get('closed'):
        # Duplicate check-in cannot reserve a second automatic journey or
        # overwrite the original check-in location/evidence.
        _try_start(previous_id, previous)
        return payload(previous_id, previous)
    if checkin.get('custom_face_status') in ('Pending Approval', 'Rejected') or checkin.get('custom_location_status') in ('Pending Approval', 'Rejected'):
        tenant_bench_logger.info(
            f"Attendance trip skipped at check-in {checkin_id}: face/location approval pending "
            f"(face={checkin.get('custom_face_status')}, location={checkin.get('custom_location_status')})",
            "ATTENDANCE_TRIP")
        return _skipped('approval_pending')
    current = unpack(checkin.get(CONTEXT_FIELD))
    if not current:
        current = _new_context(data, checkin)
        save(checkin_id, current)
    _try_start(checkin_id, current)
    tenant_bench_logger.info(
        f"Attendance trip check-in {checkin_id}: journey_id={current.get('journey_id')}, "
        f"started={bool(current.get('started_at'))}, error={current.get('start_error')}",
        "ATTENDANCE_TRIP")
    return payload(checkin_id, current)


def _new_context(data, checkin):
    """Build the initial context for a check-in that is now allowed to own an
    automatic Journey (used by both check-in storage and approval flows)."""
    employee = checkin.employee
    required = bool(int(frappe.db.get_single_value('NetraNext Settings', 'enable_odometer_reading') or 0))
    return dict(enabled=True, employee=employee,
        user_id=frappe.db.get_value('Employee', employee, 'user_id'),
        anchor=dict(latitude=data.get('latitude'), longitude=data.get('longitude'),
                    accuracy=data.get('tracking_accuracy'), timestamp=epoch_ms(checkin.time)),
        closed=False, journey_id='attendance-' + checkin.name,
        odometer_required=required, pending_start=required, pending_end=False)


def start_after_approval(checkin_id):
    """Approval-flow trigger: a check-in whose face/location evidence was
    pending at capture becomes eligible to start its automatic Journey only
    when the approval lands. No-op for check-outs, disabled settings,
    still-pending evidence, already-started or superseded check-ins."""
    checkin_fields = frappe.db.get_value('Employee Checkin', checkin_id,
        ['name', 'employee', 'log_type', 'time', 'latitude', 'longitude',
         'custom_face_status', 'custom_location_status'], as_dict=True)
    if not checkin_fields:
        return None
    if (checkin_fields.log_type or '').upper() != 'IN':
        return None
    employee = checkin_fields.employee
    lock_employee(employee)
    previous_id, previous = latest(employee)
    if previous_id and previous_id != checkin_id:
        _reconcile_open(previous_id, previous, next_checkin=checkin_fields)
    if not enabled():
        return _skipped('feature_disabled')
    if checkin_fields.custom_face_status in ('Pending Approval', 'Rejected') or \
            checkin_fields.custom_location_status in ('Pending Approval', 'Rejected'):
        return _skipped('approval_pending')
    if previous_id and previous_id != checkin_id and previous and not previous.get('closed'):
        # A newer open check-in owns the session; a late approval of an older
        # check-in must not hijack or duplicate it.
        return _skipped('newer_checkin_active')
    current = unpack(frappe.db.get_value('Employee Checkin', checkin_id, CONTEXT_FIELD))
    if not current:
        # The check-in row itself is the evidence source here (frappe._dict
        # serves both the anchor data and the check-in attributes).
        current = _new_context(checkin_fields, checkin_fields)
        save(checkin_id, current)
    _try_start(checkin_id, current)
    tenant_bench_logger.info(
        f"Attendance trip after approval of {checkin_id}: journey_id={current.get('journey_id')}, "
        f"started={bool(current.get('started_at'))}, error={current.get('start_error')}",
        "ATTENDANCE_TRIP")
    return payload(checkin_id, current)


def _mark_closed(context, end_time, end_point, **marks):
    if context.get('auto_ended'):
        # The trip already ended automatically: the check-out closes the
        # attendance session but never moves the journey's recorded end.
        context.update(closed=True, checkout_time=str(end_time), **marks)
    else:
        context.update(closed=True, end_time=str(end_time), end_point=end_point, **marks)
    context['pending_end'] = bool(context.get('odometer_required') and context.get('started_at') and not context.get('end_photo_received'))


def handle_checkout_stored(data, checkout_id):
    employee = data['employee_id']
    lock_employee(employee)
    checkin_id, context = latest(employee)
    if not context:
        return None
    if epoch_ms(data['time']) < float(context['anchor']['timestamp']):
        return None  # A delayed checkout must not close a newer check-in.
    # Finish an owned automatic Journey even if settings changed mid-trip.
    if not context.get('closed'):
        _mark_closed(context, data['time'], dict(latitude=data.get('latitude'), longitude=data.get('longitude')),
                     checkout_id=checkout_id)
    save(checkin_id, context)
    name = frappe.db.get_value('NetraNext Journey',
        {'employee': employee, 'flutter_journey_id': context['journey_id']}, 'name')
    if name:
        _write_journey(checkin_id, context)
    return payload(checkin_id, context)


def _recorded_checkout(context):
    """First check-out logged after this session's check-in. The check-out
    hook normally closes the session itself; this finds one it missed (hook
    failure, or a check-out recorded outside the app)."""
    rows = frappe.get_all('Employee Checkin', filters={
        'employee': context['employee'], 'log_type': 'OUT',
        'time': ['>', local_time(float(context['anchor']['timestamp']))]},
        fields=['name', 'time', 'latitude', 'longitude'], order_by='time asc, creation asc', limit=1)
    return rows[0] if rows else None


def _point_time(value):
    """System-zone wall time of a stored GPS point (epoch ms or ISO 8601)."""
    if isinstance(value, (int, float)):
        return local_time(value)
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(system_zone()).replace(tzinfo=None)
    return dt


def _last_recorded_point(context):
    """Time and place of the newest GPS point on the session's Journey."""
    raw = frappe.db.get_value('NetraNext Journey',
        {'employee': context['employee'], 'flutter_journey_id': context['journey_id']}, 'raw_gps_data')
    try:
        points = unpack(raw)
    except ValueError:
        points = []
    for point in reversed(points if isinstance(points, list) else []):
        when = _point_time(point.get('timestamp')) if isinstance(point, dict) else None
        if when is not None:
            return when, dict(latitude=point.get('latitude'), longitude=point.get('longitude'))
    return None, None


def _reconcile_open(checkin_id, context, next_checkin=None):
    """Close an open session whose end it missed: a check-out logged after
    it, or - once `next_checkin` arrives - a session left open from an
    earlier day (forgotten check-out), so every new check-in gets its own
    trip and odometer flow. A same-day repeat check-in keeps the session.
    The trip completes through the same Journey path as check-out."""
    if not context or context.get('closed'):
        return False
    anchor_ms = (context.get('anchor') or {}).get('timestamp')
    if anchor_ms is None:
        return False
    checkout = _recorded_checkout(context)
    if checkout:
        end_time = checkout.time
        end_point = dict(latitude=checkout.latitude, longitude=checkout.longitude)
        marks = dict(checkout_id=checkout.name)
    elif next_checkin is not None and \
            local_time(float(anchor_ms)).date() < get_datetime(next_checkin.time).date():
        next_time = get_datetime(next_checkin.time)
        end_time, end_point = _last_recorded_point(context)
        if end_time is None or end_time > next_time:
            end_time, end_point = next_time, None
        marks = dict(superseded_by=next_checkin.name)
    else:
        return False
    _mark_closed(context, end_time, end_point, **marks)
    save(checkin_id, context)
    tenant_bench_logger.info(
        f"Attendance trip session {checkin_id} closed at {end_time} "
        f"({'missed check-out ' + checkout.name if checkout else 'superseded by check-in ' + next_checkin.name})",
        "ATTENDANCE_TRIP")
    try:
        _complete_closed_journey(context['employee'], checkin_id, context)
    except Exception:
        # The session stays closed; state refreshes and the app's final
        # sync retry completing its Journey.
        frappe.log_error(frappe.get_traceback(), 'Attendance Journey Close')
    return True


def prepare_auto_sync(data):
    """Validate ownership and enforce server-held chronology/evidence."""
    employee = data['employee_id']
    checkin_id = data.get('attendance_checkin')
    if not checkin_id:
        frappe.throw('Automatic journey requires its attendance check-in.')
    checkin_id, context = latest(employee, checkin_id)
    if not context or not context.get('started_at') or data.get('journey_id') != context.get('journey_id'):
        frappe.throw('Journey does not match its attendance check-in.')
    existing = frappe.db.get_value('NetraNext Journey',
        {'employee': employee, 'flutter_journey_id': context['journey_id']}, 'name')
    if not existing:
        conflict = frappe.db.get_value('NetraNext Journey', {'employee': employee, 'status': 'In Progress'}, 'name')
        if conflict:
            frappe.throw('Another trip is already in progress.')
    from netranext_client.netranext.apis.v1.sync import _validate_odometer_sources, _save_odometer_photo
    from netranext_client.netranext.utils.odometer_units import normalize_odometer_fields
    # Start evidence belongs to the stored attendance context, never a stale heartbeat.
    if context.get('end_photo'):
        # So does end evidence once the dashboard end_photo action saved it:
        # a heartbeat, retry or older app payload never replaces it.
        for field in [k for k in data if k.startswith('end_odometer')]:
            data.pop(field)
    end_evidence = {k: v for k, v in data.items() if k.startswith('end_odometer')}
    normalize_odometer_fields(end_evidence)
    data.update(end_evidence)
    _validate_odometer_sources({k: data[k] for k in ('end_odometer', 'end_odometer_source') if k in data})
    if data.get('end_odometer') is not None and data.get('end_odometer_photo'):
        previous_photo = frappe.db.get_value('NetraNext Journey', existing, 'end_odometer_photo') if existing else None
        photo = previous_photo if previous_photo and data['end_odometer_photo'] == previous_photo else _save_odometer_photo(data['end_odometer_photo'], context['journey_id'], 'end')
        if not photo:
            frappe.throw('End odometer photo could not be saved.')
        data['end_odometer_photo'] = photo
    data['start_time'] = context['started_at']
    data['attendance_checkin'] = checkin_id
    if data.get('status') == 'Completed' and not ended(context):
        context.update(closed=True, end_time=str(data.get('end_time') or now_datetime()),
                       pending_end=bool(context.get('odometer_required')))
    if ended(context):
        # Includes the app's final sync after an automatic end: the trip
        # stays Completed at the server's end time and attendance stays open.
        data.update(status='Completed', end_time=context['end_time'])
    # Dashboard capture happens after check-in starts the trip. Persist that
    # evidence on this same Journey and keep it authoritative on later syncs.
    for field in ('start_odometer', 'start_odometer_photo', 'start_odometer_source', 'start_odometer_original', 'start_odometer_unit'):
        data.pop(field, None)
    if not context.get('pending_start') and context.get('start_photo'):
        data.update(start_odometer=context['start_reading'], start_odometer_photo=context['start_photo'],
                    start_odometer_source=context['start_source'])
        if context.get('start_unit'):
            data.update(start_odometer_original=context['start_original'], start_odometer_unit=context['start_unit'])
    if context.get('end_photo'):
        data.update(end_odometer=context['end_reading'], end_odometer_photo=context['end_photo'],
                    end_odometer_source=context.get('end_source'))
        if context.get('end_unit'):
            data.update(end_odometer_original=context['end_original'], end_odometer_unit=context['end_unit'])
    if data.get('end_odometer') is not None and data.get('end_odometer_photo'):
        if context.get('start_reading') is not None and float(data['end_odometer']) < float(context['start_reading']):
            frappe.throw('End odometer cannot be below start odometer.')
        context['pending_end'] = False
        context['end_photo_received'] = True
        context['end_source'] = data.get('end_odometer_source')
    save(checkin_id, context)
    metadata = unpack(data.get('metadata') or (frappe.db.get_value('NetraNext Journey', existing, 'metadata') if existing else None))
    metadata['attendance'] = dict(checkin_id=checkin_id, odometer_required=context.get('odometer_required'),
        pending_start=context.get('pending_start'), pending_end=context.get('pending_end'),
        start_source=context.get('start_source'), end_source=context.get('end_source'),
        late_start_photo=context.get('late_start_photo'), **end_metadata(context))
    data['metadata'] = json.dumps(metadata)
    data['reason'] = REASON
    return context


def _complete_closed_journey(employee, checkin_id, context):
    """Finish a closed context's linked Journey when its completion write
    failed (checkout hook error / crash). Replays the same completion the
    checkout path performs; a delayed/duplicate reconciliation is guarded by
    the context's own closed state and the completed-record guard."""
    name = frappe.db.get_value('NetraNext Journey',
        {'employee': employee, 'flutter_journey_id': context['journey_id']}, 'name')
    if not name:
        return
    if frappe.db.get_value('NetraNext Journey', name, 'status') == 'In Progress':
        _write_journey(checkin_id, context)


def _finite(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _claim_start_reminder(data, checkin_id, context):
    """Atomically consume the one-time 100 m start-odometer reminder.

    The employee lock is already held by action(). Eligibility is rechecked
    server-side (open context, active linked Journey, required and still
    pending start evidence, no consumed receipt); the caller's fix buffer is
    validated with the shared movement validator so GPS drift, stale,
    future, duplicate or implausible fixes can never fire the reminder.
    """
    from netranext_client.netranext.utils.movement_validation import evaluate_movement
    receipt = context.get('start_reminder') or {}
    if receipt.get('claimed'):
        return dict(context=payload(checkin_id, context), enabled=enabled(),
                    claimed=False, suppressed=True)
    if context.get('closed'):
        frappe.throw('Attendance is already checked out.')
    if not context.get('started_at'):
        frappe.throw('Attendance trip has not started.')
    if not context.get('odometer_required') or not context.get('pending_start'):
        # Photo accepted (or odometer not required) in the meantime: the
        # reminder is permanently ineligible, never deferred.
        return dict(context=payload(checkin_id, context), enabled=enabled(),
                    claimed=False, suppressed=True)
    status = frappe.db.get_value('NetraNext Journey',
        {'employee': context['employee'], 'flutter_journey_id': context['journey_id']}, 'status')
    if status != 'In Progress':
        return dict(context=payload(checkin_id, context), enabled=enabled(),
                    claimed=False, suppressed=True)

    anchor_raw = context.get('anchor') or {}
    anchor = dict(latitude=_finite(anchor_raw.get('latitude')),
                  longitude=_finite(anchor_raw.get('longitude')),
                  accuracy=_finite(anchor_raw.get('accuracy')),
                  timestamp=_finite(anchor_raw.get('timestamp')))
    if anchor['latitude'] is None or anchor['longitude'] is None or anchor['timestamp'] is None:
        frappe.throw('Attendance check-in anchor is incomplete.')
    fixes_raw = data.get('fixes')
    if not isinstance(fixes_raw, list) or not fixes_raw:
        frappe.throw('Movement evidence is required.')
    fixes = []
    for fix in fixes_raw:
        fix = fix if isinstance(fix, dict) else {}
        accuracy = _finite(fix.get('accuracy'))
        if accuracy is not None and accuracy < 0:
            frappe.throw('Movement evidence contains an invalid accuracy.')
        fixes.append(dict(latitude=_finite(fix.get('latitude')),
                          longitude=_finite(fix.get('longitude')),
                          accuracy=accuracy,
                          timestamp=_finite(fix.get('timestamp'))))
    evaluation = evaluate_movement(anchor, fixes, now_ms=epoch_ms(now_datetime()))
    if evaluation['status'] != 'confirmed':
        frappe.throw('Movement is not confirmed beyond the 100-meter threshold.')
    context['start_reminder'] = dict(kind='start', claimed=True,
        claim_id=data.get('claim_id'), claimed_at=str(now_datetime()))
    save(checkin_id, context)
    return dict(context=payload(checkin_id, context), enabled=enabled(), claimed=True)


def _late_photo_allowed(context, phase):
    """A checked-out session still accepts the odometer evidence it is
    missing - exactly once per phase - so a completed attendance trip can be
    finished from the dashboard after check-out. Submitted evidence is never
    replaced, and sessions that never started a trip accept nothing."""
    if not context.get('started_at') or not context.get('odometer_required'):
        return False
    if phase == 'start':
        return bool(context.get('pending_start')) and not context.get('start_photo')
    return bool(context.get('pending_end')) and not context.get('end_photo')


def _photo_reading(data, phase):
    """Canonical KM reading for an attendance odometer photo, or None.

    None is accepted only for the read-only exception flow: the employee
    could not get an automatic reading (NetraNext Settings > Allow Manual
    Odometer Reading Edit is off), so the photo is submitted with source
    'unreadable' and an administrator records the value from the photo.
    """
    if not data.get(f'{phase}_odometer_photo'):
        frappe.throw('An odometer photo is required.')
    reading = data.get(f'{phase}_odometer')
    if reading is None:
        if data.get(f'{phase}_odometer_source') != 'unreadable':
            frappe.throw('An odometer reading and photo are required.')
        return None
    value = float(reading)
    if not 0 <= value <= 9999999 * 1.609344:
        frappe.throw('Invalid odometer reading.')
    return value


def _skip_end_photo(checkin_id, context):
    """The employee confirmed checking out without an End Odometer photo.

    Only a checked-out session can skip it (the app calls this right after a
    successful check-out), so a failed check-out leaves the trip and its end
    photo option untouched. The trip is simply recorded without end evidence:
    no reading is invented, and an already captured photo is never touched.
    Idempotent.
    """
    if not context.get('closed'):
        frappe.throw('The End Odometer photo can only be skipped after check-out.')
    if not context.get('started_at') or not context.get('odometer_required') or context.get('end_photo'):
        return
    context.update(pending_end=False, end_photo_waived=True, end_waived_at=str(now_datetime()))
    save(checkin_id, context)
    # Journey metadata feeds expense-claim eligibility (pending flags): keep it
    # in step with the context instead of waiting for the next app sync.
    name = frappe.db.get_value('NetraNext Journey',
        {'employee': context['employee'], 'flutter_journey_id': context['journey_id']}, 'name')
    if name:
        try:
            metadata = unpack(frappe.db.get_value('NetraNext Journey', name, 'metadata'))
        except ValueError:
            metadata = {}
        metadata = metadata if isinstance(metadata, dict) else {}
        metadata['attendance'] = dict(metadata.get('attendance') or {}, pending_end=False, end_photo_waived=True)
        frappe.db.set_value('NetraNext Journey', name, 'metadata', json.dumps(metadata), update_modified=False)


def action(data):
    """Small actions on the existing store_journey request contract."""
    employee = data['employee_id']
    lock_employee(employee)
    checkin_id, context = latest(employee, data.get('attendance_checkin'))
    # A check-out this session missed ends it before any action applies.
    _reconcile_open(checkin_id, context)
    operation = data['attendance_action']
    if operation == 'state':
        if context and not context.get('closed'):
            # Transient failures retry; a permanent active-trip conflict
            # never back-dates a start once the conflicting trip ends.
            if not context.get('start_conflict'):
                _try_start(checkin_id, context)
            # Backstop for the every-minute scheduler: keep the shift-end
            # schedule current and end an overdue trip before reporting.
            from netranext_client.netranext.utils import attendance_trip_end
            try:
                attendance_trip_end.refresh(checkin_id, context)
                attendance_trip_end.auto_end_if_due(checkin_id, context)
            except Exception:
                frappe.log_error(frappe.get_traceback(), 'Attendance Trip End')
        elif context and context.get('closed'):
            # Reconcile a checkout whose completion write failed: the
            # context is closed but the linked Journey is still running.
            # The closed session is reported either way so the app stops
            # tracking; its final sync and later refreshes retry the write.
            try:
                _complete_closed_journey(employee, checkin_id, context)
            except Exception:
                frappe.log_error(frappe.get_traceback(), 'Attendance Journey Close')
        return dict(context=payload(checkin_id, context) if context else None, enabled=enabled())
    if not context:
        frappe.throw('No attendance check-in to update.')
    if operation == 'claim_start_odometer_reminder':
        return _claim_start_reminder(data, checkin_id, context)
    if operation == 'snooze_trip_end':
        from netranext_client.netranext.utils import attendance_trip_end
        outcome = attendance_trip_end.snooze(checkin_id, context, data.get('hours'),
                                             version=data.get('version'), request_id=data.get('request_id'))
        return dict(context=payload(checkin_id, context), enabled=enabled(), **outcome)
    if operation == 'start_photo':
        if context.get('closed') and not _late_photo_allowed(context, 'start'):
            frappe.throw('Start odometer photo can only be submitted while checked in.')
        from netranext_client.netranext.apis.v1.sync import _save_odometer_photo, _validate_odometer_sources
        from netranext_client.netranext.utils.odometer_units import normalize_odometer_fields
        normalize_odometer_fields(data)
        value = _photo_reading(data, 'start')
        _validate_odometer_sources(data)
        photo = _save_odometer_photo(data['start_odometer_photo'], context['journey_id'], 'start')
        if not photo:
            frappe.throw('Odometer photo could not be saved.')
        previous = dict(context)
        context.update(start_photo=photo, start_reading=value,
                       start_source=data.get('start_odometer_source'),
                       start_original=data.get('start_odometer_original'), start_unit=data.get('start_odometer_unit'),
                       start_captured_at=str(now_datetime()), pending_start=False)
        save(checkin_id, context)
        if context.get('started_at'):
            try:
                _write_journey(checkin_id, context)
            except Exception:
                save(checkin_id, previous)
                raise
    elif operation == 'end_photo':
        # Same contract as start_photo. Captured from the dashboard either
        # while checked in, or after check-out while the completed trip's end
        # evidence is still pending (the dashboard End Odometer card).
        if context.get('closed') and not _late_photo_allowed(context, 'end'):
            frappe.throw('End odometer photo can only be submitted while checked in.')
        if context.get('pending_start'):
            frappe.throw('Submit the start odometer photo before the end odometer photo.')
        from netranext_client.netranext.apis.v1.sync import _save_odometer_photo, _validate_odometer_sources
        from netranext_client.netranext.utils.odometer_units import normalize_odometer_fields
        normalize_odometer_fields(data)
        value = _photo_reading(data, 'end')
        if value is not None and context.get('start_reading') is not None and value < float(context['start_reading']):
            frappe.throw('End odometer cannot be below start odometer.')
        _validate_odometer_sources(data)
        photo = _save_odometer_photo(data['end_odometer_photo'], context['journey_id'], 'end')
        if not photo:
            frappe.throw('Odometer photo could not be saved.')
        previous = dict(context)
        context.update(end_photo=photo, end_reading=value,
                       end_source=data.get('end_odometer_source'),
                       end_original=data.get('end_odometer_original'), end_unit=data.get('end_odometer_unit'),
                       end_captured_at=str(now_datetime()), pending_end=False, end_photo_received=True)
        save(checkin_id, context)
        if context.get('started_at'):
            try:
                _write_journey(checkin_id, context)
            except Exception:
                save(checkin_id, previous)
                raise
    elif operation == 'skip_end_photo':
        _skip_end_photo(checkin_id, context)
    elif operation == 'confirm':
        # Compatibility for old apps: confirmation is now an idempotent
        # check-in start, and the former GPS fixes are deliberately ignored.
        if context.get('closed'):
            frappe.throw('Attendance is already checked out.')
        _ensure_started(checkin_id, context)
    else:
        frappe.throw('Unknown attendance journey action.')
    return dict(context=payload(checkin_id, context), enabled=enabled())

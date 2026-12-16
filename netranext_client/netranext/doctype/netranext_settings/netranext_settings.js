 // Copyright (c) 2024, NetraNext and contributors
// For license information, please see license.txt

frappe.ui.form.on('NetraNext Settings', {
    onload: function(frm) {
        frm.set_df_property('central_server_url', 'reqd', 0);
        if (!frm.doc.central_server_url) {
            frm.set_value('central_server_url', 'https://netranext.m.frappe.cloud');
        }
    },
    refresh: function(frm) {
        frm.set_df_property('central_server_url', 'reqd', 0);
        // Ensure Central Server URL has default value populated
        if (!frm.doc.central_server_url) {
            let defaultUrl = (window.NetraNextConfig && window.NetraNextConfig.apiBaseUrl) ? 
                window.NetraNextConfig.apiBaseUrl : 'https://netranext.m.frappe.cloud';
            frm.set_value('central_server_url', defaultUrl);
        }

        if (!frm.doc.expense_claim_type) {
            frm.set_value('expense_claim_type', 'Travel');
        }

        netranext_mobile_access.render(frm);

        // If token exists, load the decrypted value into the DOM input element to enable the show/hide eye toggle
        if (frm.doc.api_key && frappe.user.has_role('System Manager')) {
            frappe.call({
                method: 'netranext_client.netranext.doctype.netranext_settings.netranext_settings.reveal_api_key',
                callback: function(r) {
                    if (r.message && frm.fields_dict.api_key && frm.fields_dict.api_key.$input) {
                        frm.fields_dict.api_key.$input.val(r.message);
                    }
                }
            });
        }

        // If no token is entered, show a helpful message
        if (!frm.doc.api_key) {
            frm.dashboard.set_headline(__('Please enter your Integration Token (Setup Token) provided via email to activate this client bench.'));
        } else if (frappe.user.has_role('System Manager')) {
            frm.add_custom_button(__('Reveal Token'), function() {
                frappe.call({
                    method: 'netranext_client.netranext.doctype.netranext_settings.netranext_settings.reveal_api_key',
                    callback: function(r) {
                        if (r.message) {
                            let d = new frappe.ui.Dialog({
                                title: __('Integration Token'),
                                fields: [
                                    {
                                        label: __('Token'),
                                        fieldname: 'token_display',
                                        fieldtype: 'Data',
                                        read_only: 1,
                                        default: r.message
                                    }
                                ],
                                primary_action_label: __('Copy to Clipboard'),
                                primary_action: function() {
                                    frappe.utils.copy_to_clipboard(r.message);
                                    d.hide();
                                    frappe.show_alert({
                                        message: __('Integration Token copied to clipboard'),
                                        indicator: 'green'
                                    });
                                }
                            });
                            d.show();
                        }
                    }
                });
            });
        }
    },
    before_save: function(frm) {
        frm.set_df_property('central_server_url', 'reqd', 0);
        if (!frm.doc.central_server_url) {
            frm.set_value('central_server_url', 'https://netranext.m.frappe.cloud');
        }
    },
    after_save: function(frm) {
        // After saving, if token exists, automatically test connection
        if (frm.doc.api_key) {
            frappe.call({
                method: 'netranext_client.netranext.doctype.netranext_settings.netranext_settings.test_connection',
                freeze: true,
                freeze_message: __('Verifying connection with Central Orchestrator...'),
                callback: function(r) {
                    frm.reload_doc();
                    if (!r.exc) {
                        frappe.show_alert({
                            message: __('Connection verified successfully!'),
                            indicator: 'green'
                        });
                    }
                },
                error: function(r) {
                    frm.reload_doc();
                }
            });
        }
    }
});


// Settings > Mobile User Access: select this tenant's users within the Count
// configured on the NetraNext Service. The Service owns the Count and the
// subscription Start/End Date (inherited by every selected user) and stores the
// selection; nothing here is saved into NetraNext Settings. Dates are read-only.
const netranext_mobile_access = {
    method: (name) => `netranext_client.netranext.apis.v1.mobile_user_access.${name}`,
    can_manage: () => frappe.user.has_role('System Manager') || frappe.user.has_role('NetraNext Admin'),

    render(frm) {
        const field = frm.fields_dict.mobile_user_access_html;
        if (!field) return;
        const $wrapper = field.$wrapper;
        if (!this.can_manage()) {
            frm.toggle_display('mobile_user_access_section', false);
            return;
        }
        if (!frm.doc.api_key || !frm.doc.tenant_id) {
            $wrapper.html(`<p class="text-muted">${__('Connect this site to the NetraNext Service (Integration Token and Test Connection) to manage mobile users.')}</p>`);
            return;
        }
        $wrapper.html(`<p class="text-muted">${__('Loading mobile users…')}</p>`);
        this.watch_visibility(frm);
        frappe.call({ method: this.method('get_status') })
            .then(r => this.draw(frm, $wrapper, r.message))
            .catch(() => $wrapper.html(`<p class="text-danger">${__('Mobile user access could not be loaded from the NetraNext Service.')}</p>`));
    },

    // Re-read the Service status when the tab becomes visible again, so a
    // renewal or expiry while the page was open is reflected (TC-70).
    watch_visibility(frm) {
        if (this._visibility_bound) return;
        this._visibility_bound = true;
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible' && cur_frm && cur_frm.doctype === 'NetraNext Settings') {
                this.render(cur_frm);
            }
        });
    },

    draw(frm, $wrapper, data) {
        if (!data) return;
        const esc = frappe.utils.escape_html;
        const fmt = (d) => d ? frappe.datetime.str_to_user(d) : '-';
        const status = data.subscription_status;
        const dates_set = !!(data.start_date && data.end_date);
        let summary = '';
        if (data.integrity_ok === false) {
            summary += `<div class="alert alert-danger">${__('Mobile access records for your company were changed outside the NetraNext Service and are under review. Users cannot be added or removed until your NetraNext administrator resolves this.')}</div>`;
        }
        if (!data.configured) {
            summary += `<div class="alert alert-warning">${__('Mobile user Count is not configured for your company. No users can be added. Contact your NetraNext administrator.')}</div>`;
        } else if (status === 'Expired') {
            // TC-70: explicit expired state, not just a status pill.
            summary += `<div class="alert alert-danger"><b>${__('Subscription expired')}</b> — ${__('Your company\'s mobile subscription ended on {0}. Mobile users cannot sign in and no users can be added. Contact your NetraNext administrator to renew.', [fmt(data.end_date)])}</div>`;
        } else {
            const cls = data.over_limit ? 'alert-danger' : (data.remaining ? 'alert-info' : 'alert-warning');
            let text = `<b>${__('{0} / {1} Users Used', [data.used, data.count])}</b>`;
            if (data.over_limit) {
                text += ` — ${__('{0} over the limit. The {0} most recently added user(s) cannot use the mobile app; remove users to restore access.', [data.over_limit])}`;
            } else if (!data.remaining) {
                text += ` — ${__('Limit reached. Remove a user or ask your NetraNext administrator to increase the Count.')}`;
            } else {
                text += ` — ${__('{0} more can be added.', [data.remaining])}`;
            }
            summary += `<div class="alert ${cls}">${text}</div>`;
            if (status === 'Upcoming') {
                summary += `<div class="alert alert-info">${__('Your mobile subscription starts on {0}. Selected users can sign in from that day.', [fmt(data.start_date)])}</div>`;
            }
        }
        const pill = this.status_pill(status);
        if (data.configured) {
            summary += `<div class="mb-2">${__('Subscription')}: <b>${fmt(data.start_date)}</b> ${__('to')} <b>${fmt(data.end_date)}</b> ${pill}</div>`;
        }
        if (data.configured && !dates_set) {
            summary += `<div class="alert alert-warning">${__('Mobile access Start Date and End Date are not configured for your company. No users can be added. Contact your NetraNext administrator.')}</div>`;
        }
        const can_add = data.configured && dates_set && status !== 'Expired' && data.remaining > 0
            && data.tenant_status === 'Active' && data.integrity_ok !== false;
        const rows = (data.users || []).map((u, i) => {
            let row_status = pill;
            if (u.disabled) row_status = this.status_pill('Disabled');
            else if (u.within_count === false) row_status = this.status_pill('Over Count');
            const user_note = !u.user_exists ? ` <span class="text-muted">(${__('not on this site')})</span>`
                : (!u.user_enabled ? ` <span class="text-muted">(${__('disabled')})</span>` : '');
            return `<tr>
                <td>${esc(u.tenant_user)}${user_note}<div class="text-muted small">${esc(u.full_name || '')}</div></td>
                <td>${fmt(u.start_date)}</td>
                <td>${fmt(u.end_date)}</td>
                <td>${row_status}</td>
                <td class="text-right">
                    <button class="btn btn-xs btn-danger nn-remove" data-idx="${i}">${__('Remove')}</button>
                </td></tr>`;
        }).join('');
        const add_title = status === 'Expired' ? __('Subscription expired') : '';
        $wrapper.html(`${summary}
            <div class="mb-2"><button class="btn btn-sm btn-primary nn-add" ${can_add ? '' : 'disabled'} title="${esc(add_title)}">${__('Add User')}</button>
            <button class="btn btn-sm btn-default nn-refresh">${__('Refresh')}</button></div>
            <table class="table table-bordered table-sm">
                <thead><tr><th>${__('User')}</th><th>${__('Start Date')}</th><th>${__('End Date')}</th><th>${__('Status')}</th><th></th></tr></thead>
                <tbody>${rows || `<tr><td colspan="5" class="text-muted">${__('No users have mobile access yet.')}</td></tr>`}</tbody>
            </table>`);
        $wrapper.find('.nn-refresh').on('click', () => this.render(frm));
        $wrapper.find('.nn-add').on('click', () => { if (can_add) this.add(frm, data); });
        $wrapper.find('.nn-remove').on('click', (e) => this.remove(frm, data.users[$(e.currentTarget).data('idx')]));
    },

    status_pill(status) {
        const colors = { 'Active': 'green', 'Upcoming': 'orange', 'Expired': 'red', 'Disabled': 'gray', 'Over Count': 'red' };
        return `<span class="indicator-pill ${colors[status] || 'gray'}">${__(status || 'Not Configured')}</span>`;
    },

    add(frm, data) {
        // Start/End Date are the tenant's subscription dates from the Service:
        // shown read-only and never sent back; the Service ignores client dates.
        const dialog = new frappe.ui.Dialog({
            title: __('Add Mobile User'),
            fields: [
                { fieldname: 'user', fieldtype: 'Link', options: 'User', label: __('User'), reqd: 1,
                  get_query: () => ({ filters: { enabled: 1, name: ['not in', ['Administrator', 'Guest']] } }),
                  onchange: () => {
                      if (!dialog.get_value('user')) return;
                      // Always fetch the current dates (they may change after a renewal).
                      frappe.call({ method: this.method('get_status') }).then(r => {
                          if (!r.message) return;
                          data = r.message;
                          dialog.set_values({ start_date: data.start_date, end_date: data.end_date });
                          if (data.subscription_status === 'Expired') {
                              dialog.hide();
                              this.draw(frm, frm.fields_dict.mobile_user_access_html.$wrapper, data);
                          }
                      });
                  } },
                { fieldname: 'start_date', fieldtype: 'Date', label: __('Start Date'), read_only: 1,
                  default: data.start_date },
                { fieldname: 'col_break_dates', fieldtype: 'Column Break' },
                { fieldname: 'end_date', fieldtype: 'Date', label: __('End Date'), read_only: 1,
                  default: data.end_date }
            ],
            primary_action_label: __('Save'),
            primary_action: (values) => {
                frappe.call({
                    method: this.method('save_user'),
                    args: { user: values.user },
                    freeze: true,
                    freeze_message: __('Saving mobile access…')
                }).then(r => {
                    dialog.hide();
                    frappe.show_alert({ message: __('Mobile access saved'), indicator: 'green' });
                    this.draw(frm, frm.fields_dict.mobile_user_access_html.$wrapper, r.message);
                }).catch(() => {
                    // The status may have changed (e.g. expired); show the current state.
                    dialog.hide();
                    this.render(frm);
                });
            }
        });
        dialog.show();
    },

    remove(frm, row) {
        frappe.confirm(__('Remove mobile access for {0}? They will be signed out of the mobile app.', [frappe.utils.escape_html(row.tenant_user)]), () => {
            frappe.call({
                method: this.method('remove_user'),
                args: { user: row.tenant_user },
                freeze: true
            }).then(r => {
                frappe.show_alert({ message: __('Mobile access removed'), indicator: 'green' });
                this.draw(frm, frm.fields_dict.mobile_user_access_html.$wrapper, r.message);
            });
        });
    }
};

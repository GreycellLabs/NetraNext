(function() {
    // NetraNext Live Tracking Page - Real-time active trip monitoring

    // State scoped inside the page closure
    var mapViewData = {
        trips: [],
        selectedId: null,
        unselectedColor: '#3b82f6', // Blue
        selectedColor: '#10b981',   // Green
        map: null,
        layers: {},
        markers: {},
    };

    var currentFilters = {
        user: '',
        search: '',
        status: '',
        department: ''
    };

    var availableUsers = [];

    var liveTrackingInterval = null;
    var pageWrapper = null;

    // Helper function to format time to 12-hour (AM/PM) in local timezone
    function format_time_12hr(timeStr) {
        if (!timeStr || timeStr === '-' || timeStr === 'Pending...') return timeStr || '-';
        // Attendance-trip start points written by older code carry epoch-ms
        // numbers; String methods below would throw and abort rendering.
        if (typeof timeStr === 'number') timeStr = new Date(timeStr).toISOString();
        timeStr = String(timeStr);
        
        if (timeStr.includes('AM') || timeStr.includes('PM')) {
            return timeStr;
        }

        try {
            var date;
            var formattedStr = timeStr.toString().trim();
            
            if (formattedStr.includes('-') && (formattedStr.includes(':') || formattedStr.includes('T'))) {
                if (formattedStr.includes('T')) {
                    formattedStr = formattedStr.replace('T', ' ');
                }
                var parts = formattedStr.split(' ');
                var dateParts = parts[0].split('-');
                var timeParts = parts[1].split(':');
                date = new Date(
                    parseInt(dateParts[0]),
                    parseInt(dateParts[1]) - 1,
                    parseInt(dateParts[2]),
                    parseInt(timeParts[0]),
                    parseInt(timeParts[1]),
                    parseInt(timeParts[2] || 0)
                );
            } else {
                var today = new Date();
                var timeParts = formattedStr.split(':');
                date = new Date(
                    today.getFullYear(),
                    today.getMonth(),
                    today.getDate(),
                    parseInt(timeParts[0]),
                    parseInt(timeParts[1]),
                    parseInt(timeParts[2] || 0)
                );
            }

            if (isNaN(date.getTime())) {
                return fallback_parse_time(timeStr);
            }

            var hours = date.getHours();
            var minutes = date.getMinutes();
            var ampm = hours >= 12 ? 'PM' : 'AM';
            hours = hours % 12;
            hours = hours ? hours : 12;
            
            var hrStr = hours < 10 ? '0' + hours : hours;
            var minStr = minutes < 10 ? '0' + minutes : minutes;
            
            return hrStr + ':' + minStr + ' ' + ampm;
        } catch (e) {
            console.error("Error formatting time:", e);
            return fallback_parse_time(timeStr);
        }
    }

    function fallback_parse_time(timeStr) {
        var timePart = timeStr;
        if (timeStr.includes('T')) {
            timePart = timeStr.split('T')[1];
        } else if (timeStr.includes(' ')) {
            timePart = timeStr.split(' ')[1];
        }
        
        if (!timePart) return timeStr;
        var parts = timePart.trim().split(':');
        if (parts.length < 2) return timeStr;

        var hours = parseInt(parts[0]);
        var minutes = parts[1].split('.')[0].replace('Z', '');
        if (isNaN(hours)) return timeStr;
        
        var ampm = hours >= 12 ? 'PM' : 'AM';
        hours = hours % 12;
        hours = hours ? hours : 12;
        return (hours < 10 ? '0' + hours : hours) + ':' + minutes + ' ' + ampm;
    }

    function formatDate(dateString) {
        if (!dateString) return '-';
        try {
            var formattedStr = dateString.toString().replace(/[\r\n]+/g, ' ').trim();
            if (formattedStr.includes('-') && (formattedStr.includes(':') || formattedStr.includes('T'))) {
                if (!formattedStr.includes('T')) {
                    formattedStr = formattedStr.replace(' ', 'T');
                }
                if (!formattedStr.endsWith('Z') && !formattedStr.includes('+')) {
                    formattedStr += 'Z';
                }
                var date = new Date(formattedStr);
                if (!isNaN(date.getTime())) {
                    var yyyy = date.getFullYear();
                    var mm = String(date.getMonth() + 1).padStart(2, '0');
                    var dd = String(date.getDate()).padStart(2, '0');
                    return yyyy + '-' + mm + '-' + dd;
                }
            }
        } catch (e) {
            console.error("Error formatting date:", e);
        }
        
        var dateStr = dateString.toString().replace(/[\r\n]+/g, ' ').trim();
        if (dateStr.includes('T')) {
            return dateStr.split('T')[0];
        }
        var firstSpace = dateStr.indexOf(' ');
        if (firstSpace > 0) {
            return dateStr.substring(0, firstSpace);
        }
        return dateStr;
    }

    function load_leaflet_library(callback) {
        if (typeof L !== 'undefined') {
            callback();
            return;
        }

        $('<link>')
            .attr('rel', 'stylesheet')
            .attr('href', '/assets/frappe/js/lib/leaflet/leaflet.css')
            .appendTo('head');

        $.getScript('/assets/frappe/js/lib/leaflet/leaflet.js')
            .done(function() {
                callback();
            })
            .fail(function() {
                console.error("Failed to load Leaflet library");
                frappe.msgprint({
                    title: 'Map Library Error',
                    message: 'Failed to load the map library. Please refresh the page.',
                    indicator: 'red'
                });
            });
    }

    frappe.pages['netranext-live-tracking'].on_page_load = function (wrapper) {
        pageWrapper = $(wrapper);
        var page = frappe.ui.make_app_page({
            parent: wrapper,
            title: 'Live Tracking',
            single_column: true
        });

        page.set_title('Live Tracking');

        // Server nudge when a journey is created or changes status (e.g. an
        // attendance check-in starting a trip, or check-out ending it). The
        // event carries no data; the reload goes through the same
        // permission-scoped API as polling. Debounced so a burst of
        // check-ins triggers one reload.
        var realtimeReloadTimer = null;
        frappe.realtime.on('netranext_journey_changed', function() {
            if (!$(wrapper).is(':visible')) return;
            clearTimeout(realtimeReloadTimer);
            realtimeReloadTimer = setTimeout(function() {
                load_trip_data(true);
            }, 1500);
        });

        page.add_button(__('Refresh'), function() {
            load_trip_data(false);
        }, 'refresh');

        page.add_button(__('Full Screen'), function() {
            toggle_fullscreen();
        }, 'expand');

        $(wrapper).find(".layout-main-section").css({"max-width": "100%", "padding": "0"});
        $(wrapper).find(".page-container").css({"max-width": "100%", "padding": "0"});
        $(wrapper).css({"padding": "0"});
        $(".page-body").css("overflow", "hidden");

        var html = `
            <div class="trip-map-view">
                <!-- Top Horizontal Filter Bar (Frappe Filter Pill Style) -->
                <div class="top-filter-bar">
                    <div class="filter-item">
                        <select id="user-filter" class="j-input" style="min-width: 180px;">
                            <option value="">User</option>
                        </select>
                    </div>
                    <div class="filter-item">
                        <select id="status-filter" class="j-input" style="min-width: 130px;">
                            <option value="">Status</option>
                            <option value="live">Live</option>
                            <option value="offline">Offline</option>
                        </select>
                    </div>
                    <div class="filter-item">
                        <select id="department-filter" class="j-input" style="min-width: 150px;">
                            <option value="">Department</option>
                        </select>
                    </div>
                    <button class="frappe-clear-btn" id="clear-filters">Clear</button>
                </div>

                <div class="map-view-body">
                    <!-- Sidebar -->
                    <div class="trip-sidebar">
                        <div class="trip-list-container" id="trip-list-content">
                            <div style="text-align: center; padding: 20px;">
                                <div class="loader-spinner" style="margin: 0 auto 16px;"></div>
                                <div style="color: var(--t-text-muted);">Loading active trips...</div>
                            </div>
                        </div>
                    </div>

                    <!-- Map -->
                    <div class="map-content">
                        <div id="live-tracking-map"></div>

                        <!-- Map Overlays -->
                        <div class="map-overlay-controls">
                            <button class="j-btn" id="fit-all-routes" title="Fit all visible routes">Fit All</button>
                            <button class="j-btn" id="fit-selected" title="Center on selected route">Selected</button>
                        </div>

                        <div class="map-overlay-stats" id="view-stats" style="display:none;">
                            <div style="font-size: 11px; text-transform: uppercase; color: var(--t-text-muted); font-weight: 700; margin-bottom: 4px;">Active Trips</div>
                            <div style="font-size: 18px; font-weight: 900; color: var(--t-text);" id="total-dist">0.0 km</div>
                            <div style="font-size: 12px; color: var(--t-text-muted); font-weight: 600;" id="total-count">0 active trips</div>
                        </div>
                    </div>
                </div>
            </div>
        `;

        $(page.main).empty().append( /* nosemgrep */ html);

        // Reset Page Local State
        mapViewData.trips = [];
        mapViewData.selectedId = null;
        mapViewData.layers = {};
        mapViewData.markers = {};

        currentFilters.user = '';
        currentFilters.search = '';
        currentFilters.status = '';
        currentFilters.department = '';

        // Set up Event Handlers
        setup_event_handlers();

        // Listen for hide event to clean up the polling interval immediately
        $(wrapper).on('hide', function() {
            if (liveTrackingInterval) {
                clearInterval(liveTrackingInterval);
                liveTrackingInterval = null;
            }
        });
    };

    frappe.pages['netranext-live-tracking'].on_page_show = function (wrapper) {
        pageWrapper = $(wrapper);
        if (!mapViewData || !mapViewData.map) {
            // Load Leaflet library and initialize map when container is attached and visible in DOM
            load_leaflet_library(function() {
                initialize_map();

                setTimeout(function() {
                    if (mapViewData.map) {
                        mapViewData.map.invalidateSize();
                    }
                }, 500);

                // Load data initially
                load_trip_data(false);

                // Start Auto Polling (every 10 seconds)
                start_polling(wrapper);
            });
        } else {
            setTimeout(function() {
                if (mapViewData.map) {
                    mapViewData.map.invalidateSize();
                }
            }, 300);

            // Clean previous selection and refresh cleanly
            mapViewData.selectedId = null;
            load_trip_data(false);
            start_polling(wrapper);
        }
    };

    // Start real-time background polling
    function start_polling(wrapper) {
        if (liveTrackingInterval) {
            clearInterval(liveTrackingInterval);
        }

        liveTrackingInterval = setInterval(function() {
            // Stop polling if the page container is no longer visible in DOM (navigated away)
            if (!$(wrapper).is(':visible')) {
                console.log("Live Tracking page is not visible, clearing polling interval.");
                clearInterval(liveTrackingInterval);
                liveTrackingInterval = null;
                return;
            }

            load_trip_data(true); // Silent reload
        }, 10000);
    }

    // Helper: Get today's date in YYYY-MM-DD format
    function get_today_date() {
        var today = new Date();
        var dd = String(today.getDate()).padStart(2, '0');
        var mm = String(today.getMonth() + 1).padStart(2, '0');
        var yyyy = today.getFullYear();
        return yyyy + '-' + mm + '-' + dd;
    }

    // Load real active trip data from API
    function load_trip_data(silent) {
        if (!silent) {
            pageWrapper.find('#trip-list-content').html( /* nosemgrep */ `
                <div style="text-align: center; padding: 20px;">
                    <div class="loader-spinner" style="margin: 0 auto 16px;"></div>
                    <div style="color: var(--t-text-muted);">Loading active trips...</div>
                </div>
            `);
        }

        var args = {
            ignore_dates: 1,
            status: 'In Progress'
        };
        if (currentFilters.user) {
            args.user_id = currentFilters.user;
        }

        frappe.call({
            method: "netranext_client.netranext.apis.v1.dashboard.get_dashboard_data",
            args: args,
            callback: function(response) {
                if (response.message && response.message.status === 'success') {
                    var data = response.message.data || {};
                    var allTrips = data.journeys || [];
                    availableUsers = data.all_users || [];

                    var activeTrips = allTrips.filter(function(t) {
                        return t.status === 'In Progress';
                    });

                    // Enrich active trips with coordinates for map display
                    activeTrips.forEach(function(trip) {
                        trip.coordinates = generate_trip_coordinates(trip);
                    });

                    mapViewData.trips = activeTrips;
                    populate_user_filter();
                    populate_department_filter();
                    update_view(silent);

                    // If a trip was previously selected and is still active, pan to its latest point only on manual actions
                    if (!silent && mapViewData.selectedId && mapViewData.layers[mapViewData.selectedId]) {
                        var polyline = mapViewData.layers[mapViewData.selectedId];
                        var latlngs = polyline.getLatLngs();
                        if (latlngs.length > 0 && mapViewData.map) {
                            mapViewData.map.panTo(latlngs[latlngs.length - 1]);
                        }
                    }
                } else {
                    if (!silent) {
                        show_error_message('No active trips found.');
                    }
                }
            },
            error: function(xhr, status, error) {
                console.error("Live Tracking API Error:", xhr, status, error);
                if (!silent) {
                    show_error_message('Failed to connect to server.');
                }
            }
        });
    }

    // Generate coordinates for active trip
    function generate_trip_coordinates(trip) {
        if (trip.raw_coordinates && trip.raw_coordinates.length > 0) {
            return trip.raw_coordinates.map(function(coord) {
                return [coord.latitude || coord.lat, coord.longitude || coord.lng];
            });
        }

        if (trip.start_latitude && trip.start_longitude) {
            var startLat = parseFloat(trip.start_latitude);
            var startLon = parseFloat(trip.start_longitude);

            // Active trip might not have an end coordinate if it is in progress
            var endLat = trip.end_latitude ? parseFloat(trip.end_latitude) : (startLat + 0.005);
            var endLon = trip.end_longitude ? parseFloat(trip.end_longitude) : (startLon + 0.005);

            var coords = [];
            var waypoints = Math.min(5, Math.max(2, Math.round(trip.distance_km || 3)));

            for (var i = 0; i < waypoints; i++) {
                var ratio = i / (waypoints - 1);
                var lat = startLat + (endLat - startLat) * ratio;
                var lon = startLon + (endLon - startLon) * ratio;
                coords.push([lat, lon]);
            }
            return coords;
        }

        // Demo fallback for active trips
        var baseLat = 12.9716;
        var baseLon = 77.5946;
        var offset = 0.01;
        var coords = [];
        for (var i = 0; i < 4; i++) {
            coords.push([baseLat + offset + (i * 0.003), baseLon + offset + (i * 0.003)]);
        }
        return coords;
    }

    function update_view(isAutoUpdate) {
        render_trip_list(isAutoUpdate);
        render_trips_on_map(isAutoUpdate);
        update_stats();

        if (mapViewData.map) {
            mapViewData.map.invalidateSize();
        }
    }

    function update_stats() {
        var trips = get_filtered_trips();

        if (trips.length > 0) {
            var totalKm = trips.reduce(function(sum, t) {
                return sum + (parseFloat(t.distance_km) || 0);
            }, 0);

            pageWrapper.find('#total-dist').text(totalKm.toFixed(2) + " km");
            pageWrapper.find('#total-count').text(trips.length + " active trips");
            pageWrapper.find('#view-stats').fadeIn();
        } else {
            // Reset first: when the last trip ends (e.g. at check-out) the
            // old count must not linger if the fade never completes.
            pageWrapper.find('#total-dist').text("0.00 km");
            pageWrapper.find('#total-count').text("0 active trips");
            pageWrapper.find('#view-stats').fadeOut();
        }
    }

    function show_error_message(message) {
        var errorHtml = '<div style="text-align: center; padding: 40px;">' +
            '<div style="font-size: 48px; margin-bottom: 16px;">📍</div>' +
            '<h3 style="color: #64748b; margin-bottom: 8px;">Live Tracking</h3>' +
            '<p style="color: #718096; margin-bottom: 16px;">' + message + '</p>' +
            '</div>';

        pageWrapper.find('#trip-list-content').html( /* nosemgrep */ errorHtml);
    }

    function populate_user_filter() {
        var select = pageWrapper.find('#user-filter');
        if (!select.length) return;

        var currentVal = currentFilters.user || select.val();
        select.find('option:not(:first)').remove();

        var users = {};
        availableUsers.forEach(function(user) {
            if (user && user.name) {
                users[user.name] = user.full_name || user.name;
            }
        });
        mapViewData.trips.forEach(function(t) {
            if (t.user_id) {
                users[t.user_id] = t.user_name || t.user_id;
            }
        });

        Object.keys(users).sort(function(a, b) {
            return String(users[a]).localeCompare(String(users[b]));
        }).forEach(function(userId) {
            select.append( /* nosemgrep */ '<option value="' + userId + '">' + users[userId] + '</option>');
        });

        if (currentVal) {
            select.val(currentVal);
        }
    }

    function populate_department_filter() {
        var departments = {};
        mapViewData.trips.forEach(function (t) {
            if (t.department) {
                departments[t.department] = t.department;
            }
        });

        var select = pageWrapper.find('#department-filter');
        if (select.length) {
            var currentVal = select.val();
            select.find('option:not(:first)').remove();

            Object.keys(departments).sort().forEach(function (dept) {
                select.append( /* nosemgrep */ '<option value="' + dept + '">' + departments[dept] + '</option>');
            });

            if (currentVal) {
                select.val(currentVal);
            }
        }
    }

    // Initialize map on live-tracking-map container
    function initialize_map() {
        if (typeof L === 'undefined') {
            pageWrapper.find('#live-tracking-map').html( /* nosemgrep */ 
                '<div style="text-align: center; padding: 40px; color: #8d99a6;">' +
                '<h3>Map Not Available</h3>' +
                '</div>'
            );
            return;
        }

        try {
            var mapEl = pageWrapper.find('#live-tracking-map')[0];
            mapViewData.map = L.map(mapEl).setView([12.9716, 77.5946], 12);

            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                attribution: '© OpenStreetMap contributors',
                maxZoom: 19
            }).addTo(mapViewData.map);
        } catch (error) {
            console.error("Error creating map:", error);
        }
    }

    function render_trips_on_map(isAutoUpdate) {
        if (!mapViewData.map) return;

        var trips = get_filtered_trips();
        var allPoints = [];
        var activeTripIds = {};

        // Group trips by coordinate to detect overlapping locations
        var coordsGroups = {};
        trips.forEach(function (t) {
            var coords = t.coordinates;
            if (!coords || coords.length < 1) return;
            var currentPos = coords[coords.length - 1];
            var key = currentPos[0].toFixed(5) + "," + currentPos[1].toFixed(5);
            if (!coordsGroups[key]) {
                coordsGroups[key] = [];
            }
            coordsGroups[key].push(t);
        });

        // Render groups and apply offset/spiderfying if multiple markers overlap
        Object.keys(coordsGroups).forEach(function (key) {
            var group = coordsGroups[key];
            var N = group.length;

            group.forEach(function (t, index) {
                var id = t.name || t.trip_id;
                activeTripIds[id] = true;

                var coords = t.coordinates;
                var currentPos = [coords[coords.length - 1][0], coords[coords.length - 1][1]];

                // Apply offset if there are multiple markers at the same location
                if (N > 1) {
                    var angle = (index * 2 * Math.PI) / N;
                    // ~12-15 meters offset in degrees
                    var offsetLat = Math.sin(angle) * 0.00012;
                    var offsetLng = Math.cos(angle) * 0.00012;
                    currentPos = [currentPos[0] + offsetLat, currentPos[1] + offsetLng];
                }

                var isSelected = mapViewData.selectedId === id;
                var isOffline = t.is_online === false;
                var tooltipClass = isSelected ? 'employee-map-tooltip selected-tooltip' : 'employee-map-tooltip';
                var empName = t.user_name || t.employee_name || t.user_id || t.employee;

                allPoints.push(currentPos);

                // Update existing marker in-place without removing from map!
                var existingMarkers = mapViewData.markers[id];
                if (existingMarkers && existingMarkers.length > 0) {
                    var existingMarker = existingMarkers[0];

                    // Smoothly set new position
                    existingMarker.setLatLng(currentPos);

                    // Update icon if selection or status changed
                    existingMarker.setIcon(create_live_marker_icon(isOffline, isSelected));
                    if (isSelected) {
                        existingMarker.setZIndexOffset(1000);
                    } else {
                        existingMarker.setZIndexOffset(0);
                    }

                    // Update tooltip
                    var tooltip = existingMarker.getTooltip();
                    if (tooltip) {
                        if (tooltip.getContent() !== empName) {
                            existingMarker.setTooltipContent(empName);
                        }
                    } else {
                        existingMarker.bindTooltip(empName, {
                            permanent: true,
                            direction: 'top',
                            offset: [0, -10],
                            className: tooltipClass
                        });
                    }
                } else {
                    // Create new marker for new trip
                    var markerOptions = { 
                        icon: create_live_marker_icon(isOffline, isSelected)
                    };
                    if (isSelected) {
                        markerOptions.zIndexOffset = 1000;
                    }
                    
                    var endMarker = L.marker(currentPos, markerOptions)
                        .addTo(mapViewData.map);
                    
                    endMarker.bindTooltip(empName, {
                        permanent: true,
                        direction: 'top',
                        offset: [0, -10],
                        className: tooltipClass
                    });

                    // Click on the live marker to select the trip
                    endMarker.on('click', function(e) {
                        L.DomEvent.stopPropagation(e);
                        select_trip(id, false);
                    });

                    mapViewData.markers[id] = [endMarker];
                }
            });
        });

        // Remove markers for trips that no longer exist or are filtered out
        Object.keys(mapViewData.markers).forEach(function(id) {
            if (!activeTripIds[id]) {
                mapViewData.markers[id].forEach(function(m) {
                    mapViewData.map.removeLayer(m);
                });
                delete mapViewData.markers[id];
            }
        });

        // CRITICAL: DO NOT adjust map camera view/bounds during automatic 10s background updates (isAutoUpdate === true)!
        // Only adjust camera on initial load or manual user filter action (isAutoUpdate === false).
        if (!isAutoUpdate && allPoints.length > 0 && !mapViewData.selectedId) {
            if (allPoints.length === 1) {
                mapViewData.map.setView(allPoints[0], 15);
            } else {
                mapViewData.map.fitBounds(allPoints, { padding: [50, 50] });
            }
        }
    }

    function create_marker_icon(type, color) {
        var iconColor = '#10b981'; // Green for start
        if (type === 'extended') {
            iconColor = '#fbbf24'; // Yellow for extended
        }
        
        var svg = '<svg width="32" height="32" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">' +
            '<path d="M12 2C8.13 2 5 5.13 5 9C5 14.25 12 22 12 22C12 22 19 14.25 19 9C19 5.13 15.87 2 12 2Z" fill="' + iconColor + '"/>' +
            '<circle cx="12" cy="9" r="3" fill="white"/>' +
            '</svg>';

        return L.divIcon({
            html: svg,
            className: 'custom-map-marker',
            iconSize: [32, 32],
            iconAnchor: [16, 32],
            popupAnchor: [0, -32]
        });
    }

    function create_live_marker_icon(isOffline, isSelected) {
        var markerClass = (isOffline ? 'offline' : '') + (isSelected ? ' selected' : '');
        var html = '<div class="live-marker-container ' + markerClass + '">' +
            '<div class="live-marker-dot ' + markerClass + '"></div>' +
            '<div class="live-marker-pulse ' + markerClass + '"></div>' +
            '</div>';
        return L.divIcon({
            html: html,
            className: 'custom-live-marker ' + markerClass,
            iconSize: [24, 24],
            iconAnchor: [12, 12],
            popupAnchor: [0, -12]
        });
    }

    function create_trip_popup(t, type, coord) {
        var isOffline = t.is_online === false;
        var title = type === 'start' ? 'Trip Start' : (type === 'extended' ? 'Trip Extended' : (isOffline ? '● Offline Position' : '● Live Position'));
        var accentColor = type === 'start' ? '#10b981' : (type === 'extended' ? '#fbbf24' : (isOffline ? '#64748b' : '#3b82f6'));
        var timeStr = type === 'start' ? t.start_time : (type === 'extended' ? (coord ? coord.timestamp : '') : (t.last_update_time || t.modified));
        var locationStr = type === 'start' ? trip_start_location(t) : (type === 'extended' ? point_text(coord) : current_location(t));
        var displayLocation = format_location_display(locationStr);

        return '<div class="rich-popup">' +
            '<div class="popup-header" style="border-left: 4px solid ' + accentColor + ';">' +
            '<div class="popup-title">' + title + '</div>' +
            '<div class="popup-subtitle">' + (t.user_name || t.employee_name || t.user_id || t.employee) + '</div>' +
            '</div>' +
            '<div class="popup-body">' +
            '<div class="popup-info-row">' +
            '<span class="label">Status:</span>' +
            '<span class="val" style="color: ' + (isOffline ? '#ef4444' : '#10b981') + '; font-weight: 700;">' + (isOffline ? 'Offline' : 'Active') + '</span>' +
            '</div>' +
            '<div class="popup-info-row">' +
            '<span class="label">Time:</span>' +
            '<span class="val">' + format_time_12hr(timeStr) + '</span>' +
            '</div>' +
            '<div class="popup-info-row">' +
            '<span class="label">Distance:</span>' +
            '<span class="val">' + (t.distance_km || 0) + ' km</span>' +
            '</div>' +
            '<div class="popup-info-row">' +
            '<span class="label">Location:</span>' +
            '<span class="val">' + displayLocation + '</span>' +
            '</div>' +
            '</div>' +
            '</div>';
    }

    // --- Readable locations -------------------------------------------------
    // Stored/live locations may be raw "lat, lng" text. They are resolved to a
    // short address through the cached server geocoder
    // (netranext_client.netranext.utils.geocoder.get_address) instead of
    // calling the public provider from the browser. Lookups are serialised,
    // de-duplicated per coordinate, retried on failure with a backoff, and the
    // raw coordinates are never shown: "Location unavailable" is the fallback.
    var LOCATION_UNAVAILABLE = 'Location unavailable';
    var ADDRESS_RETRY_DELAYS_MS = [25000, 60000]; // retries after the first failed attempt
    var ADDRESS_COOLDOWN_MS = 5 * 60 * 1000;      // pause before a later refresh tries again
    var addressState = {};   // key -> {address, attempts, failed, resolving, retryAt}
    var addressQueue = Promise.resolve();

    function parse_coordinates(text) {
        var m = /^\s*([-+]?\d{1,3}(?:\.\d+)?)\s*,\s*([-+]?\d{1,3}(?:\.\d+)?)\s*$/.exec(text == null ? '' : String(text));
        if (!m) return null;
        return valid_coordinates(m[1], m[2]);
    }

    function valid_coordinates(lat, lng) {
        lat = parseFloat(lat);
        lng = parseFloat(lng);
        if (isNaN(lat) || isNaN(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180 || (lat === 0 && lng === 0)) {
            return null;
        }
        return [lat, lng];
    }

    // "lat, lng" text for a GPS point ([lat, lng] array or {latitude, longitude}).
    function point_text(point) {
        if (!point) return '';
        var c = Array.isArray(point) ? valid_coordinates(point[0], point[1]) : valid_coordinates(point.latitude, point.longitude);
        return c ? c[0] + ', ' + c[1] : '';
    }

    function address_key(coords) {
        return coords[0].toFixed(5) + ',' + coords[1].toFixed(5);
    }

    function paint_address(key, text) {
        pageWrapper.find('[data-addr-key="' + key + '"]').text(text);
    }

    function fetch_address(coords) {
        return new Promise(function(resolve) {
            frappe.call({
                method: 'netranext_client.netranext.utils.geocoder.get_address',
                args: { latitude: coords[0], longitude: coords[1] },
                callback: function(r) { resolve((r && r.message) || null); },
                error: function() { resolve(null); }
            });
        });
    }

    function resolve_address(coords) {
        var key = address_key(coords);
        var st = addressState[key];
        st.resolving = true;
        st.attempts++;
        // One lookup at a time keeps us within the provider's rate limit.
        addressQueue = addressQueue.then(function() { return fetch_address(coords); }).then(function(address) {
            st.resolving = false;
            if (address) {
                st.address = address;
                st.failed = false;
                paint_address(key, address);
                return;
            }
            st.failed = true;
            paint_address(key, LOCATION_UNAVAILABLE);
            var delay = ADDRESS_RETRY_DELAYS_MS[st.attempts - 1];
            if (delay !== undefined) {
                setTimeout(function() { resolve_address(coords); }, delay);
            } else {
                st.attempts = 0;
                st.retryAt = Date.now() + ADDRESS_COOLDOWN_MS;
            }
        });
    }

    // HTML for a location. Real addresses are returned escaped; coordinates
    // become a placeholder span that is filled in once the address resolves.
    function format_location_display(locationStr) {
        var text = locationStr == null ? '' : String(locationStr).trim();
        if (!text || text === 'N/A' || text === 'Unknown location' || text === 'Start point' || text === 'End point' || text === 'Extended point') {
            return LOCATION_UNAVAILABLE;
        }
        var looksLikeCoords = /^[-+]?\d+(\.\d+)?\s*,\s*[-+]?\d+(\.\d+)?$/.test(text);
        if (!looksLikeCoords) {
            return frappe.utils.escape_html(text);
        }
        var coords = parse_coordinates(text);
        if (!coords) return LOCATION_UNAVAILABLE;

        var key = address_key(coords);
        var st = addressState[key];
        if (!st) {
            st = addressState[key] = { address: null, attempts: 0, failed: false, resolving: false, retryAt: 0 };
        }
        if (st.address) return frappe.utils.escape_html(st.address);
        if (!st.resolving && Date.now() >= st.retryAt && st.attempts === 0) {
            resolve_address(coords);
        }
        var label = st.failed ? LOCATION_UNAVAILABLE : __('Loading address...');
        return '<span data-addr-key="' + key + '">' + frappe.utils.escape_html(label) + '</span>';
    }

    // Location text for a trip: the stored address, else the first/last GPS point.
    function trip_start_location(t) {
        return t.start_location || point_text(t.coordinates && t.coordinates[0]);
    }

    function trip_end_location(t) {
        return t.end_location || current_location(t);
    }

    function current_location(t) {
        var c = t.coordinates;
        return (c && c.length) ? point_text(c[c.length - 1]) : '';
    }

    function setup_event_handlers() {
        pageWrapper.find('#user-filter').on('change', function() {
            currentFilters.user = $(this).val();
            load_trip_data(false);
        });

        pageWrapper.find('#status-filter').on('change', function() {
            currentFilters.status = $(this).val();
            update_view();
        });

        pageWrapper.find('#department-filter').on('change', function() {
            currentFilters.department = $(this).val();
            update_view();
        });

        pageWrapper.find('#clear-filters').on('click', function() {
            currentFilters.user = '';
            currentFilters.search = '';
            currentFilters.status = '';
            currentFilters.department = '';

            pageWrapper.find('#user-filter').val('');
            pageWrapper.find('#status-filter').val('');
            pageWrapper.find('#department-filter').val('');

            load_trip_data(false);
        });

        pageWrapper.find('#fit-all-routes').on('click', function() {
            var allPoints = [];
            Object.values(mapViewData.layers).forEach(function(layer) {
                layer.getLatLngs().forEach(function(p) {
                    allPoints.push(p);
                });
            });
            if (allPoints.length && mapViewData.map) {
                mapViewData.map.fitBounds(allPoints, { padding: [50, 50] });
            }
        });

        pageWrapper.find('#fit-selected').on('click', function() {
            if (mapViewData.selectedId) {
                select_trip(mapViewData.selectedId, true);
            }
        });

        $(window).on('resize', function() {
            if (mapViewData.map) {
                mapViewData.map.invalidateSize();
            }
        });
    }

    function toggle_fullscreen() {
        var element = document.querySelector('.trip-map-view');
        if (!document.fullscreenElement) {
            element.requestFullscreen().catch(function(err) {
                frappe.show_alert('Error attempting to enable full-screen: ' + err.message);
            });
        } else {
            document.exitFullscreen();
        }
    }

    function get_filtered_trips() {
        var trips = mapViewData.trips || [];
        var f = currentFilters;

        return trips.filter(function (t) {
            var matchUser = true;
            if (f.user) {
                var selected = f.user.toLowerCase();
                matchUser = (t.user_id || '').toLowerCase() === selected;
            } else if (f.search) {
                var q = f.search.toLowerCase().trim();
                var userName = (t.user_name || '').toLowerCase();
                var userId = (t.user_id || '').toLowerCase();
                matchUser = userName.includes(q) || userId.includes(q);
            }

            // Status filter: Live vs Offline
            var matchStatus = true;
            if (f.status === 'live') {
                matchStatus = t.is_online !== false;
            } else if (f.status === 'offline') {
                matchStatus = t.is_online === false;
            }

            // Department filter
            var matchDept = true;
            if (f.department) {
                matchDept = t.department === f.department;
            }

            return matchUser && matchStatus && matchDept;
        });
    }

    function render_trip_list(isAutoUpdate) {
        var trips = get_filtered_trips();
        var container = pageWrapper.find('#trip-list-content');

        // Always remove loading spinner once data arrives
        container.find('.loader-spinner').parent().remove();

        if (trips.length === 0) {
            container.empty().append( /* nosemgrep */ 
                '<div style="text-align: center; padding: 48px 20px; color: var(--t-text-muted);">' +
                '<div style="font-weight: 600;">No active trips right now.</div>' +
                '<div style="font-size: 12px; margin-top: 4px;">Live updates are automatically running.</div>' +
                '</div>'
            );
            return;
        }

        // Remove empty state placeholder if present
        if (container.find('> div:contains("No active trips")').length) {
            container.empty();
        }

        var activeTripIds = {};

        trips.forEach(function(t) {
            var id = t.name || t.trip_id;
            activeTripIds[id] = true;

            var isSelected = mapViewData.selectedId === id;
            var startLoc = trip_start_location(t);
            var currentLoc = current_location(t);
            var isOffline = t.is_online === false;

            var badgeHtml = isOffline 
                ? '<span class="card-live-badge offline"><span class="card-live-dot offline"></span>Offline</span>'
                : '<span class="card-live-badge"><span class="card-live-dot"></span>Live</span>';
            var timeStatusHtml = isOffline 
                ? '<span style="color: var(--t-danger); font-weight: 600;">Last update: ' + format_time_12hr(t.last_update_time || t.modified) + '</span>'
                : format_time_12hr(t.start_time) + ' - Present';

            var existingCard = container.find('.trip-card[data-id="' + id + '"]');

            if (existingCard.length) {
                // Update DOM elements in-place to eliminate flickering
                existingCard.toggleClass('selected', isSelected);
                existingCard.toggleClass('offline', isOffline);
                existingCard.find('.trip-card-emp').text(t.user_name || t.employee_name || t.user_id || t.employee);
                existingCard.find('.trip-card-dist').text((t.distance_km || 0) + ' km');
                existingCard.find('.card-live-badge').parent().html(badgeHtml);
                existingCard.find('.trip-card-body').prev().find('> div:first').html(timeStatusHtml);
                existingCard.find('.trip-card-body > div:first > span:last').html(format_location_display(startLoc));
                existingCard.find('.trip-card-body > div:last > span:last').html(format_location_display(currentLoc));
            } else {
                // Render new trip card
                var card = $('<div class="trip-card' + (isSelected ? ' selected' : '') + (isOffline ? ' offline' : '') + '" data-id="' + id + '">' +
                    '<div style="display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 6px;">' +
                    '<div class="trip-card-emp" style="flex: 1; font-weight: 700; font-size: 14px; color: var(--t-text); max-width: 75%; word-break: break-word;">' + 
                    (t.user_name || t.employee_name || t.user_id || t.employee) + 
                    '</div>' +
                    '<div style="flex-shrink: 0; margin-left: 8px;">' +
                    badgeHtml +
                    '</div>' +
                    '</div>' +
                    
                    '<div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 12px;">' +
                    '<div style="color: var(--t-text-muted); font-weight: 500;">' +
                    timeStatusHtml +
                    '</div>' +
                    '<div class="trip-card-dist" style="flex-shrink: 0; margin-left: 8px;">' + (t.distance_km || 0) + ' km</div>' +
                    '</div>' +
                    
                    '<div class="trip-card-body" style="gap: 4px;">' +
                    '<div style="font-size: 11px; display: flex; align-items: center; gap: 6px;">' +
                    '<span style="color: var(--t-success); font-size: 10px;">🟢</span>' +
                    '<span style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">' + format_location_display(startLoc) + '</span>' +
                    '</div>' +
                    '<div style="font-size: 11px; display: flex; align-items: center; gap: 6px;">' +
                    '<span style="color: var(--t-primary); font-size: 10px;">🔵</span>' +
                    '<span style="white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">' + format_location_display(currentLoc) + '</span>' +
                    '</div>' +
                    '</div>' +
                    '</div>'
                );

                card.on('click', function() {
                    select_trip(id, true);
                });

                container.append(card);
            }
        });

        // Remove cards for trips that are no longer active
        container.find('.trip-card').each(function() {
            var cardId = $(this).attr('data-id');
            if (!activeTripIds[cardId]) {
                $(this).remove();
            }
        });
    }

    function select_trip(id, zoom) {
        mapViewData.selectedId = id;

        pageWrapper.find('.trip-card').removeClass('selected');
        pageWrapper.find('.trip-card[data-id="' + id + '"]').addClass('selected');

        var selectedCard = pageWrapper.find('.trip-card[data-id="' + id + '"]');
        if (selectedCard.length) {
            selectedCard[0].scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }

        update_view();

        if (zoom && mapViewData.markers[id] && mapViewData.markers[id].length > 0 && mapViewData.map) {
            var marker = mapViewData.markers[id][0];
            mapViewData.map.setView(marker.getLatLng(), 16);
        }
    }
})();

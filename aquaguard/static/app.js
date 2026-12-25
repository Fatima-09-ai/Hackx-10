/* AquaGuard page script: maps and the report form. No inline scripts (strict CSP). */
(function () {
  "use strict";

  var COLOURS = {
    high: "#b42318", medium: "#c4600a", low: "#2c6e8f", unflagged: "#2c6e8f",
    unknown: "#6b7a80", confirmed: "#1f7a4d", pick: "#0b6e79"
  };
  var PAKISTAN = [30.2, 69.4];

  function colour(level, status) {
    if (status === "confirmed") return COLOURS.confirmed;
    return COLOURS[level] || COLOURS.unknown;
  }

  function baseMap(el, centre, zoom) {
    if (typeof L === "undefined") return null;
    var map = L.map(el, { scrollWheelZoom: false }).setView(centre, zoom);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);
    return map;
  }

  function pin(lat, lng, fill) {
    return L.circleMarker([lat, lng], {
      radius: 8, weight: 2, color: "#ffffff", fillColor: fill, fillOpacity: 0.95
    });
  }

  function line(text, cls) {
    var el = document.createElement("div");
    el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }

  /* ---- dashboard map ---- */
  var dash = document.getElementById("map");
  if (dash) {
    var map = baseMap(dash, PAKISTAN, 5);
    if (map) {
      fetch(dash.getAttribute("data-api"), { credentials: "same-origin" })
        .then(function (res) { return res.json(); })
        .then(function (items) {
          var points = [];
          items.forEach(function (it) {
            var box = document.createElement("div");
            box.className = "popup";
            var link = document.createElement("a");
            link.href = it.url;
            link.textContent = it.code;
            link.className = "code";
            box.appendChild(link);
            box.appendChild(line(it.place, "popup-place"));
            box.appendChild(line(it.kind_text));
            box.appendChild(line(it.level_text + " · " + it.status_text, "popup-meta"));
            pin(it.lat, it.lng, colour(it.level, it.status)).bindPopup(box).addTo(map);
            points.push([it.lat, it.lng]);
          });
          if (points.length) map.fitBounds(points, { padding: [32, 32], maxZoom: 13 });
        })
        .catch(function () { /* map stays on Pakistan; the list below still works */ });
    }
  }

  /* ---- single case map ---- */
  var caseEl = document.getElementById("casemap");
  if (caseEl) {
    var lat = parseFloat(caseEl.getAttribute("data-lat"));
    var lng = parseFloat(caseEl.getAttribute("data-lng"));
    var cmap = baseMap(caseEl, [lat, lng], 15);
    if (cmap) {
      pin(lat, lng, colour(caseEl.getAttribute("data-level"), caseEl.getAttribute("data-status"))).addTo(cmap);
    }
  }

  /* ---- report form: location picker ---- */
  var pickEl = document.getElementById("pickmap");
  if (pickEl) {
    var latIn = document.getElementById("latitude");
    var lngIn = document.getElementById("longitude");
    var pmap = baseMap(pickEl, PAKISTAN, 5);
    var marker = null;

    var place = function (a, b, recentre) {
      if (!pmap) return;
      if (marker) marker.setLatLng([a, b]);
      else marker = pin(a, b, COLOURS.pick).addTo(pmap);
      if (recentre) pmap.setView([a, b], Math.max(pmap.getZoom(), 16));
    };
    var fromInputs = function () {
      var a = parseFloat(latIn.value), b = parseFloat(lngIn.value);
      if (isFinite(a) && isFinite(b)) place(a, b, true);
    };

    if (pmap) {
      pmap.on("click", function (e) {
        latIn.value = e.latlng.lat.toFixed(6);
        lngIn.value = e.latlng.lng.toFixed(6);
        place(e.latlng.lat, e.latlng.lng, false);
      });
    }
    latIn.addEventListener("change", fromInputs);
    lngIn.addEventListener("change", fromInputs);
    fromInputs();

    var locate = document.getElementById("locate");
    if (locate) {
      if (!navigator.geolocation) locate.hidden = true;
      locate.addEventListener("click", function () {
        locate.disabled = true;
        navigator.geolocation.getCurrentPosition(function (pos) {
          latIn.value = pos.coords.latitude.toFixed(6);
          lngIn.value = pos.coords.longitude.toFixed(6);
          fromInputs();
          locate.disabled = false;
        }, function () {
          locate.disabled = false;
        }, { enableHighAccuracy: true, timeout: 15000 });
      });
    }
  }

  /* ---- report form: show the fields for the chosen kind ---- */
  var form = document.getElementById("report-form");
  if (form) {
    var sync = function () {
      var checked = form.querySelector("input[name=kind]:checked");
      var kind = checked ? checked.value : "leak";
      Array.prototype.forEach.call(form.querySelectorAll("[data-kind]"), function (el) {
        el.hidden = el.getAttribute("data-kind") !== kind;
      });
    };
    Array.prototype.forEach.call(form.querySelectorAll("input[name=kind]"), function (r) {
      r.addEventListener("change", sync);
    });
    sync();
  }
})();

/* AquaGuard page script: maps, the report form, feed interactions and live AI
   workflow progress. No inline scripts (strict CSP); every feature also works
   without JavaScript through normal forms and links. */
(function () {
  "use strict";

  var COLOURS = {
    high: "#b42318", medium: "#c4600a", low: "#2c6e8f", unflagged: "#2c6e8f",
    unknown: "#6b7a80", confirmed: "#0e7a43", pick: "#0e7a43", campaign: "#7c3aed"
  };
  var PAKISTAN = [30.2, 69.4];
  var csrf = (document.querySelector("input[name=csrf]") || {}).value || "";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function colour(level, status) {
    if (status === "confirmed") return COLOURS.confirmed;
    return COLOURS[level] || COLOURS.unknown;
  }

  function baseMap(el, centre, zoom) {
    if (typeof L === "undefined") return null;
    var map = L.map(el, { scrollWheelZoom: false }).setView(centre, zoom);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: "&copy; OpenStreetMap contributors"
    }).addTo(map);
    return map;
  }

  function pin(lat, lng, fill, radius) {
    return L.circleMarker([lat, lng], {
      radius: radius || 8, weight: 2, color: "#ffffff", fillColor: fill, fillOpacity: 0.95
    });
  }

  function line(text, cls) {
    var el = document.createElement("div");
    el.textContent = text;
    if (cls) el.className = cls;
    return el;
  }

  function popup(title, url, rows) {
    var box = document.createElement("div");
    box.className = "popup";
    var link = document.createElement("a");
    link.href = url;
    link.textContent = title;
    link.className = "code";
    box.appendChild(link);
    rows.forEach(function (r) { box.appendChild(line(r[0], r[1])); });
    return box;
  }

  function post(form) {
    var data = new FormData(form);
    return fetch(form.action, {
      method: "POST", body: data, credentials: "same-origin",
      headers: { "X-Requested-With": "fetch" }
    }).then(function (res) {
      if (res.status === 401) {
        return res.json().then(function (j) { window.location.href = j.login; throw new Error("login"); });
      }
      if (!res.ok) throw new Error("failed");
      return res.json();
    });
  }

  /* ---- photo uploads: shrink only photos that would not fit the host's request limit ----
     Online hosts accept small requests (Vercel: 4.5 MB). Shrinking re-encodes a photo, which
     drops its date and GPS (clues for reviewers), so photos that already fit go untouched. */
  var uploadLimit = parseInt(document.body.getAttribute("data-upload-limit"), 10) || 0;
  var shrinking = typeof WeakMap === "function" ? new WeakMap() : null;   // form -> job
  var SIDE = 1600;   // the server keeps at most this many pixels per side anyway

  function shrink(file) {
    return new Promise(function (resolve) {
      var img = new Image();
      var url = URL.createObjectURL(file);
      img.onload = function () {
        var scale = Math.min(1, SIDE / Math.max(img.naturalWidth, img.naturalHeight));
        var canvas = document.createElement("canvas");
        canvas.width = Math.round(img.naturalWidth * scale);
        canvas.height = Math.round(img.naturalHeight * scale);
        canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
        URL.revokeObjectURL(url);
        canvas.toBlob(function (blob) {
          resolve(blob ? new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file);
        }, "image/jpeg", 0.85);
      };
      img.onerror = function () { URL.revokeObjectURL(url); resolve(file); };
      img.src = url;
    });
  }

  document.addEventListener("change", function (e) {
    var input = e.target;
    if (input.type !== "file" || !input.form || !input.files || !input.files.length) return;
    if (input.getAttribute("data-shrunk")) { input.removeAttribute("data-shrunk"); return; }
    if (!uploadLimit || !shrinking || typeof DataTransfer !== "function") return;
    var files = Array.prototype.slice.call(input.files);
    var budget = uploadLimit * 0.8 / files.length;   // leave room for the other fields
    if (!files.some(function (f) { return f.size > budget; })) return;
    var form = input.form;
    var job = Promise.all(files.map(function (f) { return f.size > budget ? shrink(f) : f; }))
      .then(function (out) {
        var dt = new DataTransfer();
        out.forEach(function (f) { dt.items.add(f); });
        input.files = dt.files;
        input.setAttribute("data-shrunk", "1");      // the change below is ours: skip it here
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }).catch(function () {}).then(function () { shrinking.delete(form); });
    shrinking.set(form, job);
  }, true);

  document.addEventListener("submit", function (e) {
    var form = e.target;
    var job = shrinking && shrinking.get(form);
    if (!job) return;
    e.preventDefault();                 // wait for the smaller photos, then send as clicked
    e.stopImmediatePropagation();
    var submitter = e.submitter || null;
    job.then(function () {
      if (form.requestSubmit) form.requestSubmit(submitter); else form.submit();
    });
  }, true);

  /* ---- explore map: cases and campaigns ---- */
  var dash = document.getElementById("map");
  if (dash) {
    var map = baseMap(dash, PAKISTAN, 5);
    if (map) {
      var points = [];
      var near = dash.getAttribute("data-near");
      var fit = function () {
        if (near) {
          var p = near.split(",");
          map.setView([parseFloat(p[0]), parseFloat(p[1])], 12);
        } else if (points.length) {
          map.fitBounds(points, { padding: [32, 32], maxZoom: 13 });
        }
      };
      var jobs = [
        fetch(dash.getAttribute("data-api"), { credentials: "same-origin" }).then(function (r) { return r.json(); })
          .then(function (items) {
            items.forEach(function (it) {
              pin(it.lat, it.lng, colour(it.level, it.status)).bindPopup(
                popup(it.code, it.url, [[it.place, "popup-place"], [it.kind_text], [it.level_text + " · " + it.status_text, "popup-meta"]])
              ).addTo(map);
              points.push([it.lat, it.lng]);
            });
          })
      ];
      var campaignsUrl = dash.getAttribute("data-campaigns");
      if (campaignsUrl) {
        jobs.push(fetch(campaignsUrl, { credentials: "same-origin" }).then(function (r) { return r.json(); })
          .then(function (items) {
            items.forEach(function (it) {
              pin(it.lat, it.lng, COLOURS.campaign, 10).bindPopup(
                popup(it.headline, it.url, [[it.org, "popup-place"], [it.place, "popup-meta"]])
              ).addTo(map);
              points.push([it.lat, it.lng]);
            });
          }));
      }
      Promise.all(jobs).then(fit).catch(fit);
    }
  }

  /* ---- single case map ---- */
  var caseEl = document.getElementById("casemap");
  if (caseEl) {
    var lat = parseFloat(caseEl.getAttribute("data-lat"));
    var lng = parseFloat(caseEl.getAttribute("data-lng"));
    var cmap = baseMap(caseEl, [lat, lng], 15);
    if (cmap) pin(lat, lng, colour(caseEl.getAttribute("data-level"), caseEl.getAttribute("data-status"))).addTo(cmap);
  }

  /* ---- location picker (report form, new campaign) ---- */
  var pickEl = document.getElementById("pickmap");
  if (pickEl) {
    var latIn = document.getElementById("latitude");
    var lngIn = document.getElementById("longitude");
    var pmap = baseMap(pickEl, PAKISTAN, 5);
    var marker = null;
    var place = function (a, b, recentre) {
      if (!pmap) return;
      if (marker) marker.setLatLng([a, b]);
      else marker = pin(a, b, COLOURS.pick, 10).addTo(pmap);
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
        }, function () { locate.disabled = false; }, { enableHighAccuracy: true, timeout: 15000 });
      });
    }
  }

  /* ---- report form: photo preview, AI category suggestion, conditional fields ---- */
  var form = document.getElementById("report-form");
  if (form) {
    var WATER_READINGS = ["contamination", "hand_pump"];
    var sync = function () {
      var picked = $("input[name=category]:checked", form);
      var cat = picked ? picked.value : "";
      $$("[data-show=issue]", form).forEach(function (el) { el.hidden = cat === "contamination"; });
      $$("[data-show=water]", form).forEach(function (el) {
        el.hidden = WATER_READINGS.indexOf(cat) < 0;
        if (cat === "contamination") el.open = true;
      });
    };
    $$("input[name=category]", form).forEach(function (r) { r.addEventListener("change", sync); });
    sync();

    var photo = document.getElementById("photo");
    var zone = document.getElementById("dropzone");
    var desc = document.getElementById("description");
    var box = document.getElementById("suggest");
    var boxText = document.getElementById("suggest-text");
    var timer = null;
    var touched = !!$("input[name=category]:checked", form);
    $$("input[name=category]", form).forEach(function (r) {
      r.addEventListener("change", function () { touched = true; });
    });
    var suggest = function () {
      var data = new FormData();
      data.append("csrf", csrf);
      data.append("description", desc.value || "");
      if (photo.files && photo.files[0]) data.append("photo", photo.files[0]);
      if (!desc.value && !(photo.files && photo.files[0])) return;
      fetch(form.getAttribute("data-suggest"), { method: "POST", body: data, credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          $$(".cat-pick", form).forEach(function (el) { el.classList.remove("is-suggested"); });
          if (!j || !j.category) { box.hidden = true; return; }
          boxText.textContent = j.text;
          box.hidden = false;
          var pick = $(".cat-pick[data-cat=" + j.category + "]", form);
          if (pick) {
            pick.classList.add("is-suggested");
            if (!touched) { $("input", pick).checked = true; sync(); }
          }
        })
        .catch(function () { box.hidden = true; });
    };
    var later = function () { clearTimeout(timer); timer = setTimeout(suggest, 600); };
    desc.addEventListener("input", later);
    photo.addEventListener("change", function () {
      var old = $("img", zone);
      if (old) old.remove();
      if (photo.files && photo.files[0]) {
        var img = document.createElement("img");
        img.alt = "";
        img.src = URL.createObjectURL(photo.files[0]);
        zone.appendChild(img);
        zone.classList.add("has-photo");
      } else {
        zone.classList.remove("has-photo");
      }
      later();
    });
  }

  /* ---- likes, saves, support: update without reloading ---- */
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (f.classList.contains("js-react")) {
      e.preventDefault();
      var btn = $("button", f);
      btn.disabled = true;
      post(f).then(function (j) {
        btn.classList.toggle("is-on", j.active);
        btn.setAttribute("aria-pressed", j.active ? "true" : "false");
        var n = $(".n", btn);
        if (n) n.textContent = j.count >= 1000 ? (j.count / 1000).toFixed(1).replace(".0", "") + "k" : j.count;
      }).catch(function () {}).then(function () { btn.disabled = false; });
    } else if (f.classList.contains("js-share")) {
      e.preventDefault();
      var url = window.location.origin + f.getAttribute("data-url");
      post(f).then(function (j) {
        var n = $(".n", f);
        if (n) n.textContent = j.count;
      }).catch(function () {});
      if (navigator.share) {
        navigator.share({ url: url, title: document.title }).catch(function () {});
      } else if (navigator.clipboard) {
        navigator.clipboard.writeText(url).then(function () {
          var b = $("button", f);
          b.classList.add("is-on");
          setTimeout(function () { b.classList.remove("is-on"); }, 1200);
        });
      }
    } else if (f.classList.contains("js-follow")) {
      e.preventDefault();
      var b = $("button", f);
      post(f).then(function (j) {
        b.textContent = j.active ? b.getAttribute("data-on") : b.getAttribute("data-off");
        b.classList.toggle("is-on", j.active);
      }).catch(function () {});
    } else if (f.querySelector("[data-once]")) {
      var once = f.querySelector("[data-once]");
      setTimeout(function () { once.disabled = true; }, 0);   // stop double submission
    }
  });

  /* ---- carousels: "1/4" counter ---- */
  $$("[data-carousel]").forEach(function (car) {
    var counter = car.parentNode.querySelector("[data-counter]");
    if (!counter) return;
    var total = car.children.length;
    car.addEventListener("scroll", function () {
      var i = Math.round(car.scrollLeft / car.clientWidth);
      counter.textContent = (Math.abs(i) + 1) + "/" + total;
    }, { passive: true });
  });

  /* ---- "Use my location" for Nearby ---- */
  $$("[data-near-url]").forEach(function (btn) {
    if (!navigator.geolocation) { btn.hidden = true; return; }
    btn.addEventListener("click", function () {
      btn.disabled = true;
      navigator.geolocation.getCurrentPosition(function (pos) {
        var url = btn.getAttribute("data-near-url");
        url += (url.indexOf("?") < 0 ? "?" : "&") + "near=" + pos.coords.latitude.toFixed(4) + "," + pos.coords.longitude.toFixed(4);
        window.location.href = url;
      }, function () { btn.disabled = false; }, { timeout: 15000 });
    });
  });

  /* ---- donate: custom amount field ---- */
  var custom = document.getElementById("custom-wrap");
  if (custom) {
    var syncCustom = function () {
      var c = document.getElementById("amount-custom");
      custom.hidden = !(c && c.checked);
    };
    $$("input[name=amount]").forEach(function (r) { r.addEventListener("change", syncCustom); });
    syncCustom();
  }

  /* ---- volunteer: qualification only for restricted roles ---- */
  var qual = document.getElementById("qualification-wrap");
  if (qual) {
    var syncQual = function () {
      var r = $("input[name=role]:checked");
      qual.hidden = !(r && r.getAttribute("data-qualified") === "1");
    };
    $$("input[name=role]").forEach(function (r) { r.addEventListener("change", syncQual); });
    syncQual();
  }

  /* ---- live AI workflow progress: poll the real step status ---- */
  $$("[data-agent-url]").forEach(function (panel) {
    var url = panel.getAttribute("data-agent-url");
    var tries = 0;
    var tick = function () {
      tries += 1;
      fetch(url, { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (j) {
        var flat = [];
        (j.phases || [{ steps: j.steps || [] }]).forEach(function (p) { flat = flat.concat(p.steps); });
        var rows = $$(".agent-step", panel);
        flat.forEach(function (s, i) {
          var row = rows[i];
          if (!row) return;
          row.className = "agent-step s-" + s.status;
          var label = $(".muted", row);
          if (label && s.status_text) label.textContent = s.status_text;
          if (s.summary) {
            var small = $("small", row);
            if (!small) { small = document.createElement("small"); row.lastElementChild.appendChild(small); }
            small.textContent = s.summary;
          }
        });
        if (!j.running || tries > 120) { setTimeout(function () { window.location.reload(); }, 700); return; }
        setTimeout(tick, 1000);
      }).catch(function () { if (tries < 120) setTimeout(tick, 2000); });
    };
    setTimeout(tick, 800);
  });
})();

/* Elder Activity web app: the little that needs JavaScript (ADR 0025). Every page works without it.
 * - The account menu closes on Escape or a click elsewhere.
 * - The care overview reloads its list every data-refresh seconds while the page is visible,
 *   and announces the summary to screen readers when it changes (WCAG 4.1.3).
 * - The page with a phone's setup code asks every 5 seconds whether the phone has connected, and
 *   its Share and Copy buttons send the setup message (ADR 0035). They stay hidden where the
 *   browser can't do them; the code and link are on the page either way.
 * - Settings turns alerts on this phone on and off, and sets how loud they are (ADR 0043). It
 *   registers /sw.js, which shows the notifications.
 */
(function () {
  'use strict';

  // ---- account menu (a <details> element in the header)
  var acct = document.querySelector('.acct');
  if (acct) {
    document.addEventListener('click', function (e) {
      if (acct.open && !acct.contains(e.target)) acct.open = false;
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && acct.open) { acct.open = false; acct.querySelector('summary').focus(); }
    });
  }

  // ---- adding a phone: say when it has connected
  var pairing = document.getElementById('pairing');
  if (pairing) {
    var state = document.getElementById('pairing-state');
    var words = {
      active: 'Connected. Data will appear on the day page within 15 minutes.',
      expired: 'The code has expired. Go back to Phones and choose New code.',
      removed: 'This phone was removed.'
    };
    var poll = setInterval(function () {
      if (document.visibilityState !== 'visible') return;
      fetch(pairing.getAttribute('data-status'), { credentials: 'same-origin' }).then(function (r) {
        return r.ok ? r.json() : null;
      }).then(function (body) {
        if (!body || !words[body.status]) return;
        clearInterval(poll);
        state.textContent = words[body.status];
        state.className = 'banner ' + (body.status === 'active' ? 'green' : 'amber');
      }).catch(function () { /* try again next time */ });
    }, 5000);
  }

  // ---- adding a phone: share or copy the setup message
  var message = document.getElementById('setup-message');
  if (message) {
    var shareBtn = document.getElementById('share-setup');
    var copyBtn = document.getElementById('copy-setup');
    var copyState = document.getElementById('copy-state');
    var text = message.value;
    if (navigator.share) {
      shareBtn.hidden = false;
      shareBtn.addEventListener('click', function () {
        navigator.share({ text: text }).catch(function () { /* cancelled */ });
      });
    }
    if (navigator.clipboard && window.isSecureContext) {
      copyBtn.hidden = false;
      copyBtn.addEventListener('click', function () {
        navigator.clipboard.writeText(text).then(function () {
          copyState.textContent = 'Copied. Paste it into a message to the phone.';
        }, function () {
          copyState.textContent = 'Couldn\'t copy: select the code and link above instead.';
        });
      });
    }
  }

  // ---- Settings: alerts on this phone (web push, ADR 0043)
  var pushBox = document.getElementById('push-box');
  if (pushBox && pushBox.getAttribute('data-key')) setUpPush(pushBox);

  // ---- care overview: refresh the list in place
  var box = document.getElementById('overview');
  if (!box) return;
  var seconds = parseInt(box.getAttribute('data-refresh'), 10) || 60;
  var live = document.getElementById('live');
  var summaryOf = function (root) {
    var el = root.querySelector('[data-summary]');
    return el ? el.getAttribute('data-summary') : '';
  };
  var timer = setInterval(function () {
    if (document.visibilityState !== 'visible') return;
    fetch(box.getAttribute('data-src'), { credentials: 'same-origin' }).then(function (r) {
      if (r.status === 401) { clearInterval(timer); return null; } // signed out elsewhere: stop
      return r.ok ? r.text() : null;
    }).then(function (html) {
      if (html === null || html === box.innerHTML) return;
      var before = summaryOf(box);
      box.innerHTML = html;
      var after = summaryOf(box);
      if (live && after && after !== before) live.textContent = 'Updated: ' + after;
    }).catch(function () { /* offline for a moment: try again next time */ });
  }, seconds * 1000);
  // ---- helpers for alerts on this phone
  function setUpPush(box) {
    var key = box.getAttribute('data-key');
    var csrf = box.getAttribute('data-csrf');
    var stateEl = document.getElementById('push-state');
    var onBtn = document.getElementById('push-on');
    var levels = document.getElementById('push-levels');
    var note = document.getElementById('push-note');
    var sound = document.getElementById('push-sound');
    var actions = document.getElementById('push-actions');
    var agent = navigator.userAgent;
    var apple = /iPhone|iPad|iPod/.test(agent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var label = /iPad/.test(agent) ? 'iPad' : (apple ? 'iPhone' : (/Android/.test(agent) ? 'Android' : 'computer'));
    var supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
    if (!supported) {
      document.getElementById(apple ? 'push-iphone' : 'push-unsupported').hidden = false;
      return;
    }
    var registration = null;
    var endpoint = '';

    function post(path, body) {
      return fetch(path, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF': csrf },
        body: JSON.stringify(body)
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (json) {
          if (!r.ok) throw new Error(json.problem || 'Something went wrong. Try again.');
          return json;
        });
      });
    }
    function show(on, level, words) {
      onBtn.hidden = on;
      levels.hidden = note.hidden = sound.hidden = actions.hidden = !on;
      if (on) {
        var radio = levels.querySelector('input[value="' + level + '"]');
        if (radio) radio.checked = true;
      }
      stateEl.textContent = words || (on ? '✓ Alerts are on for this phone.' : 'Alerts are off for this phone.');
    }
    function fail(err) { stateEl.textContent = err.message; }
    function keyBytes() {
      var text = (key + '===='.slice(key.length % 4 || 4)).replace(/-/g, '+').replace(/_/g, '/');
      var raw = atob(text);
      var bytes = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
      return bytes;
    }
    function turnOn(subscription, level) {
      endpoint = subscription.endpoint;
      var body = { subscription: subscription.toJSON(), label: label };
      if (level) body.level = level;
      return post('/push/on', body).then(function (r) { show(r.on, r.level); });
    }

    navigator.serviceWorker.register('/sw.js').then(function (reg) {
      registration = reg;
      return reg.pushManager.getSubscription();
    }).then(function (subscription) {
      // Already on: tell the site again, so new keys and new households are picked up.
      if (subscription && Notification.permission === 'granted') return turnOn(subscription, null);
      show(false, null, Notification.permission === 'denied'
        ? 'Notifications are blocked for this site. Allow them in the phone\'s settings for this app, then reload.'
        : '');
    }).catch(fail);

    onBtn.addEventListener('click', function () {
      if (!registration) return;
      stateEl.textContent = 'Turning on…';
      Notification.requestPermission().then(function (permission) {
        if (permission !== 'granted') {
          throw new Error('Notifications weren\'t allowed. Allow them in the phone\'s settings for this app, then try again.');
        }
        return registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes() });
      }).then(function (subscription) { return turnOn(subscription, 'urgent'); }).catch(fail);
    });
    levels.addEventListener('change', function (e) {
      post('/push/level', { endpoint: endpoint, level: e.target.value }).then(function (r) {
        show(true, r.level, '✓ Saved.');
      }).catch(fail);
    });
    document.getElementById('push-test').addEventListener('click', function () {
      stateEl.textContent = 'Sending…';
      post('/push/test', { endpoint: endpoint }).then(function () {
        stateEl.textContent = '✓ Sent. It should arrive in a few seconds.';
      }).catch(fail);
    });
    document.getElementById('push-off').addEventListener('click', function () {
      post('/push/off', { endpoint: endpoint }).then(function () {
        return registration.pushManager.getSubscription();
      }).then(function (subscription) {
        if (subscription) subscription.unsubscribe();
        show(false, null);
      }).catch(fail);
    });
  }
})();

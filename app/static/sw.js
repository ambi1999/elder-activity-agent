/* Elder Activity service worker (ADR 0043): shows alerts as phone notifications.
 * Served from /sw.js so it covers the whole site. It does nothing else: no caching, no offline pages,
 * so private pages are never kept on the phone.
 *
 * Each push carries (encrypted by the site, app/notifiers.py push_payload):
 *   title, body   the words
 *   url           where a tap goes: the alert, or Settings for a test
 *   tag           the alert's id: a newer message about the same alert replaces the older one
 *   urgent        a strong vibration, and on computers it stays until clicked (the phone's "urgent" level);
 *                 Android ignores requireInteraction: the alert stays in the notification list instead
 *   silent        no sound or vibration (the phone's "quiet" level)
 */
'use strict';

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (event) { event.waitUntil(self.clients.claim()); });

self.addEventListener('push', function (event) {
  var data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = {}; }
  var url = typeof data.url === 'string' && data.url.charAt(0) === '/' ? data.url : '/alerts';
  var options = {
    body: data.body || '',
    icon: '/static/icon-192.png',
    badge: '/static/badge-96.png',
    tag: data.tag || 'elder-activity',
    renotify: true,
    requireInteraction: !!data.urgent,
    silent: !!data.silent,
    data: { url: url }
  };
  if (data.urgent) options.vibrate = [600, 200, 600, 200, 600];
  event.waitUntil(self.registration.showNotification(data.title || 'Elder Activity', options));
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  var target = new URL((event.notification.data && event.notification.data.url) || '/alerts', self.location.origin);
  if (target.origin !== self.location.origin) return;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (windows) {
    for (var i = 0; i < windows.length; i++) {
      if (windows[i].url === target.href && 'focus' in windows[i]) return windows[i].focus();
    }
    for (var j = 0; j < windows.length; j++) {
      if ('navigate' in windows[j]) {
        return windows[j].navigate(target.href).then(function (w) { return w && w.focus(); });
      }
    }
    return self.clients.openWindow(target.href);
  }));
});

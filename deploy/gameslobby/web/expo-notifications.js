// Pineapple Hub web build: push notifications exist only in the phone app. Everything here does nothing,
// so the app's push code (src/features/notifications/push.ts) runs on the web without them.
const none = () => {};
const resolved = (v) => () => Promise.resolve(v);
module.exports = {
  setNotificationHandler: none,
  setNotificationChannelAsync: resolved(null),
  getPermissionsAsync: resolved({ status: 'denied', granted: false, canAskAgain: false }),
  requestPermissionsAsync: resolved({ status: 'denied', granted: false, canAskAgain: false }),
  getExpoPushTokenAsync: () => Promise.reject(new Error('Push notifications are not available on the web')),
  getLastNotificationResponseAsync: resolved(null),
  getLastNotificationResponse: () => null,
  useLastNotificationResponse: () => null,
  addNotificationReceivedListener: () => ({ remove: none }),
  addNotificationResponseReceivedListener: () => ({ remove: none }),
  setBadgeCountAsync: resolved(false),
  dismissAllNotificationsAsync: resolved(undefined),
  AndroidImportance: { MIN: 1, LOW: 2, DEFAULT: 3, HIGH: 4, MAX: 5 },
};

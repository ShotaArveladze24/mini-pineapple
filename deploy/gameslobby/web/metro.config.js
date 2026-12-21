// Pineapple Hub: GamesLobby's own Metro config, plus web stand-ins for modules that exist only on phones.
// Copied over the app's metro.config.js by deploy/gameslobby/install.sh, for the web build only.
const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');
const { withNativeWind } = require('nativewind/metro');

const STUBS = {
  'expo-notifications': path.join(__dirname, 'pineapple-web', 'expo-notifications.js'),
};

const config = getDefaultConfig(__dirname);
const resolve = config.resolver.resolveRequest;
config.resolver.resolveRequest = (context, name, platform) => {
  if (platform === 'web' && STUBS[name]) return { type: 'sourceFile', filePath: STUBS[name] };
  return (resolve || context.resolveRequest)(context, name, platform);
};

module.exports = withNativeWind(config, { input: './global.css' });

// Learn more: https://docs.expo.dev/guides/customizing-metro
const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');

const config = getDefaultConfig(__dirname);

// The printed-invoice wording is shared with the web app, which owns it
// (utils/invoiceReceipt.ts re-exports it), so Metro must see that folder.
config.watchFolders = [
  ...(config.watchFolders ?? []),
  path.resolve(__dirname, '../frontend/client/src/lib'),
];

module.exports = config;

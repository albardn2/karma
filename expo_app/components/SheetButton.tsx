import React from 'react';
import { ActivityIndicator, StyleSheet, TouchableOpacity } from 'react-native';
import { ThemedText } from '@/components/ThemedText';

/** The full-width button that ends a sheet or a screen. */
export function SheetButton({
  label,
  onPress,
  disabled = false,
  busy = false,
  destructive = false,
  testID,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  busy?: boolean;
  destructive?: boolean;
  testID?: string;
}) {
  const off = disabled || busy;
  return (
    <TouchableOpacity
      style={[styles.button, destructive && styles.destructive, off && styles.off]}
      onPress={onPress}
      disabled={off}
      accessibilityState={{ disabled: off, busy }}
      testID={testID}
    >
      {busy ? <ActivityIndicator color="#fff" /> : <ThemedText style={styles.text}>{label}</ThemedText>}
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  button: {
    marginTop: 16,
    backgroundColor: '#5469D4',
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: 'center',
  },
  destructive: { backgroundColor: '#dc2626' },
  off: { opacity: 0.5 },
  text: { color: '#fff', fontSize: 16, fontWeight: '700' },
});

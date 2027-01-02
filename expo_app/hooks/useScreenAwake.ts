import { useEffect } from 'react';
import { requireOptionalNativeModule } from 'expo';

interface KeepAwakeModule {
  activate?: (tag: string) => Promise<unknown>;
  deactivate?: (tag: string) => Promise<unknown>;
}

// ExpoKeepAwake ships inside every build as a dependency of `expo` itself. It is
// asked for by its native name because npm nests the JS package under expo/, where
// app code cannot import it. Optional: without it the screen just dims as usual.
const keepAwake = requireOptionalNativeModule<KeepAwakeModule>('ExpoKeepAwake');

/** Stop the screen from locking while `active`. */
export function useScreenAwake(active: boolean, tag: string) {
  useEffect(() => {
    if (!active) return;
    keepAwake?.activate?.(tag)?.catch(() => {});
    return () => {
      keepAwake?.deactivate?.(tag)?.catch(() => {});
    };
  }, [active, tag]);
}

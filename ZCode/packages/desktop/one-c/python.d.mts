export function extendPath(env?: NodeJS.ProcessEnv, platform?: NodeJS.Platform): void;
export function findPython(
  env?: NodeJS.ProcessEnv,
  platform?: NodeJS.Platform,
  tr?: (text: string) => string,
): string;
export function findPython(
  env: NodeJS.ProcessEnv,
  platform: NodeJS.Platform,
  tr: (text: string) => string,
  remaining: () => number,
): string | undefined;

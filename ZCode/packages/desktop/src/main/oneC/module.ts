export const oneCModule = {
  id: "one-c",
  requires: ["services"],
  provides: ["one-c-workspace"],
  publicEntrypoints: ["index.ts", "contract.ts"],
} as const;

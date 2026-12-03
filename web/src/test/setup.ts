import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// Testing Library cleans up by itself only with vitest's globals on.
afterEach(cleanup);
afterEach(() => vi.unstubAllGlobals());

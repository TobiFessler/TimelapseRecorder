import type { makeStore } from "@/app/store";
import { api } from "./generated";

/**
 * Offers the phone's clock to the Pi, which has no battery clock and at
 * a festival no network time; the Pi takes it only while its own clock
 * is not confirmed in this boot (L9). Nothing waits on the answer, so a
 * failure only reaches the console.
 */
export function sendPhoneTime(
  dispatch: ReturnType<typeof makeStore>["dispatch"],
): void {
  dispatch(
    api.endpoints.setClock.initiate({ phoneTime: { unix_ms: Date.now() } }),
  )
    .unwrap()
    .catch((error: unknown) => console.warn("Phone time not sent", error));
}

import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";

// Endpoints come only from codegen (generated.ts), which injects them here.
export const baseApi = createApi({
  baseQuery: fetchBaseQuery({ baseUrl: "/" }),
  refetchOnFocus: true,
  refetchOnReconnect: true,
  endpoints: () => ({}),
});

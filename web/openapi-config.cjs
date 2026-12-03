// CommonJS, so the codegen reads it without a TypeScript loader.
/** @type {import("@rtk-query/codegen-openapi").ConfigFile} */
module.exports = {
  schemaFile: "./openapi.json",
  apiFile: "./src/shared/api/baseApi.ts",
  apiImport: "baseApi",
  outputFile: "./src/shared/api/generated.ts",
  exportName: "api",
  hooks: true,
  // A server-sent event stream, not a query: events.ts reads it.
  // The thumbnail is a JPEG for an <img>, not data for the store.
  filterEndpoints: (name) => name !== "events" && name !== "getThumb",
};

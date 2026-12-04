// adapter-static: prerender EVERY route.  With the adapter's strict mode
// this is the build-time guarantee that the client ships as plain files:
// the whole "no server, no Node at runtime" contract.
export const prerender = true;

// A document has exactly one API transport. Crossing the demo boundary reloads
// the document so outstanding requests can never switch to a real backend.
export const site = import.meta.env.MODE === "site";
export const onDemoRoute = () => /^#\/demo(?:[/?]|$)/.test(window.location.hash);
export const demo = onDemoRoute();

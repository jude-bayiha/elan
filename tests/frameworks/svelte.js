import {mount} from "svelte";
import App from "./compiled.mjs";

mount(App, {target: document.getElementById("app")});
queueMicrotask(window.probeReady);
order.push("app");

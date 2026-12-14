import {readFileSync, writeFileSync} from "node:fs";
import {compile} from "svelte/compiler";

const {js} = compile(readFileSync("App.svelte", "utf8"), {filename: "App.svelte", generate: "client"});
writeFileSync("compiled.mjs", js.code);

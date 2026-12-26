const fs = require("fs");
const path = require("path");
const assert = require("assert");

const source = fs.readFileSync(path.join(__dirname, "..", "frontend", "app.js"), "utf8");
const start = source.indexOf("(function bindPhotoVideosFinalFlow()");
assert.notEqual(start, -1, "final Photo Videos flow exists");
const end = source.indexOf("})();", start);
assert.notEqual(end, -1, "final Photo Videos flow closes");
const flow = source.slice(start, end);
assert.match(flow, /narration_audio_path:photoNarrationPath/, "measured TTS file is sent for alignment");
assert.match(flow, /visual_direction:\$\("#photo-idea"\)\.value/, "original idea reaches visual planning as a binding style direction");
const assemblyStart = source.indexOf("(function bindPhotoAssemblyMonitor()");
assert.notEqual(assemblyStart, -1, "Photo Videos assembly monitor exists");
const assembly = source.slice(assemblyStart);
assert.match(assembly, /sequence:plan\.sequence,start:plan\.start,end:plan\.end,duration_seconds:plan\.duration_seconds/, "assembly keeps exact ordered segment timings");
assert.match(flow, /photo-assemble/, "the final flow creates an assembly control after image planning");
assert.doesNotMatch(assembly, /600\/Math\.max|photoClipTimings/, "assembly does not invent equal-duration slots");
console.log("Photo Videos frontend flow tests passed");

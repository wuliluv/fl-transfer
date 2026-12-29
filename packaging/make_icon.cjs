// Rebuild the checked-in Windows ICO, macOS ICNS and 256px WebView PNG from icon.svg.
// Optional tooling only: npm install --no-save @resvg/resvg-js
const fs = require("node:fs");
const path = require("node:path");
const { Resvg } = require("@resvg/resvg-js");
const asset = name => path.join(__dirname, name);
const source = fs.readFileSync(asset("icon.svg"));
const sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256];
const directory = Buffer.alloc(6 + sizes.length * 16);
directory.writeUInt16LE(1, 2);
directory.writeUInt16LE(sizes.length, 4);
let offset = directory.length;
const parts = [directory];
sizes.forEach((size, i) => {
  const png = new Resvg(source, {fitTo: {mode: "width", value: size}}).render().asPng();
  const p = 6 + 16 * i;
  directory[p] = directory[p+1] = size % 256;
  directory.writeUInt16LE(1, p+4);
  directory.writeUInt16LE(32, p+6);
  directory.writeUInt32LE(png.length, p+8);
  directory.writeUInt32LE(offset, p+12);
  offset += png.length;
  parts.push(png);
  if (size === 256) fs.writeFileSync(asset("icon.png"), png);
});
fs.writeFileSync(asset("icon.ico"), Buffer.concat(parts));

// PNG-backed ICNS chunks for the Finder, Dock and Retina displays.
const chunks = [["icp4", 16], ["icp5", 32], ["icp6", 64], ["ic07", 128], ["ic08", 256],
  ["ic09", 512], ["ic10", 1024], ["ic11", 32], ["ic12", 64], ["ic13", 256], ["ic14", 512]];
const chunk = (type, data) => {
  const header = Buffer.alloc(8);
  header.write(type, "ascii");
  header.writeUInt32BE(data.length + 8, 4);
  return Buffer.concat([header, data]);
};
fs.writeFileSync(asset("icon.icns"), chunk("icns", Buffer.concat(chunks.map(([type, size]) =>
  chunk(type, new Resvg(source, {fitTo: {mode: "width", value: size}}).render().asPng())))));

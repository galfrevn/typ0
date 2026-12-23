#!/usr/bin/env node
const fs = require("fs");

const args = process.argv.slice(2);
const file = args[0];
if (!file) {
  console.error("usage: node notes.js FILE [--reverse]");
  process.exit(2);
}

const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);
while (lines.length && lines[lines.length - 1] === "") lines.pop();
console.log(lines.join("\n"));

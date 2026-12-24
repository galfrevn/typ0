// What is on the in-memory disk when the program starts.
import type { Change } from "./shell"

const HOME = "/home/you", DIR = `${HOME}/paperboy`

export const seed = (): Change[] => [
  { kind: 1, path: `${HOME}/.typ0/config.json`, data: '{"sandbox":"off"}\n' }, // the page is one
  { kind: 2, path: DIR, data: "" },
  { kind: 1, path: `${DIR}/README.md`, data: `# paperboy

A tiny newsletter sender. Recieve a list of adresses, send one
letter to each, and keep teh bounces in a seperate file.

## Usage

    paperboy letter.md list.csv
` },
  { kind: 1, path: `${DIR}/letter.md`, data: "# Hello\n\nIssue one. Thank you for reading.\n" },
  { kind: 1, path: `${DIR}/list.csv`, data: "name,email\nAda,ada@example.com\nGrace,grace@example.com\n" },
]

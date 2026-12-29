// example.mts
import { deepStrictEqual } from "node:assert"
import { readFileSync } from "node:fs"
import { decide } from "./decide.mts"

// Read one plot, or a list of test cases
const source = new URL(process.argv[2] ?? "sample.json", import.meta.url)
const data = JSON.parse(readFileSync(source, "utf8"))

if (Array.isArray(data)) {
  // Compare every case with its expected answer
  for (const { name, input, expected } of data) deepStrictEqual(decide(input), expected, name)
  console.log(data.length + " cases passed")
} else {
  console.log(JSON.stringify(decide(data), null, 2))
}

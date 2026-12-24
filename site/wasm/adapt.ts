// Adapts a copy of the program's sources to the browser. usage: bun adapt.ts SRC_FOLDER
const src = Bun.argv[2]!
const read = (name: string) => Bun.file(`${src}/${name}`).text()

async function patch(name: string, from: string, to: string) {
  const text = await read(name)
  if (text.split(from).length !== 2) throw Error(`${name}: expected one ${JSON.stringify(from)}`)
  await Bun.write(`${src}/${name}`, text.replace(from, () => to))
}

// C becomes a service whose layer forwards to JavaScript, except for proc_spawn.
const [head, rest] = (await read("sys.blood")).split("pub extern service C {") as [string, string]
const body = rest.slice(0, rest.lastIndexOf("}"))
const extra = `
    fn web_begin() = "sys_web_begin";
    fn web_dir(path: [u8]) = "sys_web_dir";
    fn web_put(path: [u8], data: [u8]) = "sys_web_put";
    fn web_kind() -> i32 = "sys_web_kind";
    fn web_name(mut out: [u8]) -> i64 = "sys_web_name";
    fn web_data(mut out: [u8]) -> i64 = "sys_web_data";
`
const ops: string[] = [], layer: string[] = []
for (const [, name, args, ret = ""] of body.matchAll(/^    fn (\w+)\((.*?)\)( -> \w+)? = /gm)) {
  const pass = args!.split(",").filter(a => a.trim()).map(a => a.split(":")[0]!.trim()).join(", ")
  ops.push(`    fn ${name}(${args})${ret};`)
  layer.push(`    fn ${name}(${args})${ret} { ${name === "proc_spawn" ? "app.web.spawn" : "app.sys.J." + name}(${pass}) }`)
}
await Bun.write(`${src}/sys.blood`, `${head}pub extern service J {${body}${extra}}

pub service C {
${ops.join("\n")}
}

pub layer Web: C needs { app.sys.J, std.sys.Fs } {
${layer.join("\n")}
}
`)

await patch("main.blood", "    provide { std.sys.Host, app.sys.C } {\n",
  `    let env: std.sys.EnvMap = std.sys.EnvMap.from([("HOME", "/home/you"), ("PWD", "/home/you/paperboy"), ("SHELL", "/bin/sh"), ("COLORTERM", "truecolor"), ("COLORFGBG", "15;0")]) ?? std.sys.EnvMap.empty()
    provide { std.sys.MemFs, std.sys.Env.Fixed(move env), std.sys.Stdio.Null, app.sys.J, app.sys.Web } {
        app.web.seed()
`)
await patch("config.blood", "make_dir_all(path[0..i])", "make_dir_all(path[0..i].clone())")
await patch("images.blood", "create_dir_mode(dir[0..dir.len() - 7], 448)", "create_dir_mode(dir[0..dir.len() - 7].clone(), 448)")

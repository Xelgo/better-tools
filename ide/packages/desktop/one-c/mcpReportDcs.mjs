// Only registered templates of the selected report in the selected project.
import { open, queriesOf, queryWarning } from "./mcpDcsRead.mjs";

export const mainDcs = "MainDataCompositionSchema";
const property = (node, key) => node.props.find((p) => p.key === key)?.value;
const reportPath = (fqn) => "Reports/" + fqn.split(".")[1] + ".xml";
export const schemaTemplate = (fqn, fields) => /^Report\.[^.]+\.Template\.[^.]+$/.test(fqn) &&
  fields?.findLast((p) => p.name.toLowerCase() === "templatetype")?.value === "DataCompositionSchema";
const schemaFields = (op) => op.properties?.filter((p) => p.name.toLowerCase() === mainDcs.toLowerCase()) ?? [];

async function templates(api, report, path = reportPath(report)) {
  const members = (await api("children", path)).find((g) => g.type === "Template")?.children ?? [];
  const choices = [];
  for (const { label } of members) {
    if (!/^[\p{L}_][\p{L}\p{N}_]*$/u.test(label)) continue;
    const file = path.slice(0, -4) + "/Templates/" + label + ".xml";
    const doc = await api("document", file).catch(() => null);
    const item = doc?.nodes[0];
    if (item?.kind === "Template" && item.name === label && property(item, "TemplateType") === "DataCompositionSchema")
      choices.push(report + ".Template." + label);
  }
  return choices;
}

// Reject a bad reference before the first write, including references to earlier creates.
// The reader checks the saved descriptor again when it writes the property.
export async function validateSchemas(operations, project, prefixed) {
  if (project.external || !operations.some((op) => op.fqn.startsWith("Report.") &&
    (op.setAsDefault || schemaFields(op).length))) return;
  const reports = new Map();
  const schema = project.extension ? await project.api("metadata") : null;
  for (const [index, op] of operations.entries()) {
    const [kind, name, child] = op.fqn.split(".");
    if (kind !== "Report") continue;
    const step = `Операция ${index + 1}`;
    const report = kind + "." + name;
    if (op.action === "modify" && child === "Template" && op.setAsDefault)
      throw Error(`${step}, ${op.fqn}. setAsDefault действует при создании макета. Готовый макет СКД назначается в свойствах отчёта. ${assignment(op.fqn)}`);
    const fields = child ? [] : schemaFields(op);
    if (op.action === "create" && !child) {
      if (fields.length)
        throw Error(`${step}. Сначала создайте ${report} без ${mainDcs}. Затем создайте в отчёте макет СКД с setAsDefault=true, чтобы назначить его основным.`);
      const actual = schema ? prefixed(schema, name) : name;
      reports.set("Report." + actual, { choices: [] });
      continue;
    }
    const creating = op.action === "create" && child === "Template";
    if (!creating && !fields.length) continue;
    if (!reports.has(report)) {
      const { nodes: [owner] } = await project.api("document", reportPath(report)).catch((error) => {
        if (error.status !== 404) throw error;
        throw Error(`${step}. Отчёт ${report} не найден. Проверьте имя в get_metadata_objects или сначала создайте отчёт.`);
      });
      reports.set(report, { borrowed: property(owner, "ObjectBelonging") === "Adopted",
        choices: await templates(project.api, report) });
    }
    const { borrowed, choices } = reports.get(report);
    if (borrowed && (fields.length || op.setAsDefault))
      throw Error("Нельзя менять основную схему заимствованного отчёта.");
    if (creating && schemaTemplate(op.fqn, op.properties)) choices.push(op.fqn);
    else if (creating && op.setAsDefault)
      throw Error("Для setAsDefault укажите TemplateType=DataCompositionSchema. Подходящие макеты: " + (choices.join(", ") || "нет") + ".");
    for (const { value } of fields)
      if (value !== "" && !choices.includes(value))
        throw Error(`${mainDcs} принимает FQN макета СКД этого отчёта или пустую строку. Подходящие макеты: ${choices.join(", ") || "нет"}.`);
  }
}

// Do not mutate an earlier completed step: a partial answer may already be cached for replay.
export function finalHints(completed, steps) {
  return completed.map((row, i) => {
    if (!row.hint || !row.fqn.startsWith("Report.")) return row;
    const report = row.fqn.split(".Template.")[0];
    const later = steps.slice(i + 1, completed.length).findLast(({ op }) =>
      (op.fqn === report && schemaFields(op).length) || (op.fqn.startsWith(report + ".Template.") && op.setAsDefault));
    if (!later || !(later.op.setAsDefault || schemaFields(later.op).at(-1)?.value)) return row;
    const saved = { ...row };
    delete saved.hint;
    return saved;
  });
}

function assignment(fqn) {
  return `Вызовите modify_metadata для ${fqn.split(".").slice(0, 2).join(".")} с properties ` +
    JSON.stringify([{ name: mainDcs, value: fqn }]) + ".";
}

export function schemaHint(fqn) {
  return "Основная схема не задана. " + assignment(fqn);
}

export async function reportWarning(api, result, { offset = 0, limit = 100 }, entry) {
  if (!/^(External)?Report\.[^.]+$/.test(result.fqn)) return result;
  const external = result.project === "external";
  const path = external ? entry : reportPath(result.fqn);
  // A broken or missing descriptor already has a finding from check-object.
  const doc = await api("document", path).catch(() => null);
  const owner = doc?.nodes?.[0];
  if (owner?.kind !== result.fqn.split(".")[0]) return result;
  const schemas = await templates(api, result.fqn, path);
  // Append after the reader's findings, even on a separate page.
  function append(finding) {
    if (offset <= result.total && result.total < offset + limit)
      result.findings.push({ severity: "warning", line: null, ...finding });
    result.total++;
    result.warnings++;
  }
  if (!external && schemas.length && !property(owner, mainDcs) && !property(owner, "DefaultForm") &&
      property(owner, "ObjectBelonging") !== "Adopted")
    append({ code: "missing-main-dcs", path, element: result.fqn, message: schemaHint(schemas[0]) });
  for (const schema of schemas) {
    const file = path.slice(0, -4) + "/Templates/" + schema.split(".").at(-1) + "/Ext/Template.xml";
    const template = await api("document", file).catch(() => null);
    if (!template?.schema) continue;
    let queries;
    try {
      queries = queriesOf(open(template.schema));
    } catch {
      // A malformed template must not hide the reader's own findings.
      continue;
    }
    for (const query of queries) {
      const warning = queryWarning(query);
      if (warning) append({ ...warning, path: file, element: schema });
    }
  }
  result.nextOffset = offset + limit < result.total ? offset + limit : null;
  return result;
}

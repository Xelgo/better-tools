// Local Designer metadata is available while BSL Analyzer builds its project index.
window.bslContext = (() => {
  const models = new WeakMap();
  const expressions = new WeakMap();
  const key = s => (s || "").toLowerCase();
  const rpc = async (body, keepalive = false) => {
    try {
      if (!body.path && configuration) body.path=configuration.path;
      const current = body.path && serverFor(body.path);
      const response = await apiFetch("bsl", {method:"POST",headers:{"Content-Type":"application/json","X-1C-Editor":"1"},body:JSON.stringify(body),keepalive});
      if (!response.ok) return {};
      const result = await response.json();
      if (result.state === "failed" && current?.state === "ready" && current === serverFor(body.path)) {
        Object.assign(current, result, {ready: Promise.resolve("failed")});
        showServer();
        window.bslDiagnostics?.serverFailed(rootOf(body.path));
      }
      return result;
    } catch { /* The local reader can disappear while closing the window. */ }
    return {};
  };
  // 每个项目有独立的语言服务，切换项目时不能把上一个服务的就绪状态套到新项目。
  const servers = new Map();
  const refreshRoots = new Set();
  const rootOf = path => projects.forPath(path)?.cfg?.path;
  const serverFor = path => servers.get(rootOf(path));
  const engineName = "BSL Analyzer (Rust)";
  function showServer() {
    const info = active && serverFor(active.path);
    if (!info) return;
    const badge = $("bslStatus");
    badge.dataset.state = info.state;
    badge.disabled = !unavailable(info);
    if (info.state === "ready") {
      badge.textContent = engineName + " " + (info.version || "");
      badge.title = active.support === 0 ? badge.textContent : tr("Ctrl+Пробел — подсказки");
    } else if (info.state === "starting") {
      badge.textContent = info.reason || tr("{engineName} · запуск…", { engineName: (engineName) + "" });
      badge.title = badge.textContent;
    } else {
      badge.textContent = engineName + " · " + actionLabel(active.path);
      badge.title = info.reason || tr("Сервер BSL недоступен");
    }
  }
  let installing = false;
  const unavailable = info => ["missing", "failed", "cancelled"].includes(info?.state);
  function actionLabel(path) {
    const info = serverFor(path);
    if (installing) return tr("Установка…");
    if (info?.state === "cancelled") return tr("Запуск отменён · Подробнее…");
    if (info?.state === "missing" && info.asset) return tr("Не установлен · Установить…");
    return info?.state === "missing" ? tr("Недоступен · Подробнее…") : tr("Ошибка · Подробнее…");
  }
  const dialog = document.getElementById("bslDialog");
  const file = document.getElementById("bslFile");
  function details(path) {
    const root = rootOf(path);
    const info = servers.get(root);
    if (installing) return projects.showProcesses();
    if (!unavailable(info)) return;
    $("bslTitle").textContent = engineName + " " + (info.release || "");
    $("bslReason").textContent = info.reason || tr("Не удалось связаться с сервером BSL.");
    const [before, after] = tr("Для ручной установки скачайте файл {file} со страницы выпуска.").split("{file}");
    const fileName = $("bslAsset");
    fileName.textContent = info.asset || "";
    fileName.parentElement.replaceChildren(before, fileName, after);
    const link = $("bslRelease");
    link.href = link.textContent = "https://github.com/itrous/bsl-analyzer/releases/tag/v" + info.release;
    $("bslManual").hidden = $("bslOffline").hidden = $("bslDownload").hidden = !info.asset;
    $("bslRetry").hidden = !!info.asset && info.state === "missing";
    $("bslRetry").onclick = () => restart(root, "retry");
    $("bslDownload").onclick = () => restart(root, "install");
    $("bslOffline").onclick = () => file.click();
    file.onchange = () => {
      if (file.files[0]) void restart(root, "install", file.files[0]);
    };
    if (!dialog.open) dialog.showModal();
  }
  document.getElementById("bslDismiss").onclick = () => dialog.close();
  document.getElementById("bslStatus").onclick = () => details(active.path);
  async function restart(root, action, archive) {
    if (installing) return;
    dialog.close();
    installing = true;
    showServer();
    projects.showProcesses();
    try {
      const request = archive ? apiFetch("bsl", {
        method: "POST", headers: {"Content-Type":"application/octet-stream", "X-1C-Editor":"1"},
        body: archive,
      }).then(response => response.json()) : rpc({action, path:root});
      projects.processStarted();
      const result = await request;
      if (!result.retry) {
        status(result.error || tr("Нет ответа от службы рабочей области."), true);
        return;
      }
      // 旧的 Promise 已经以 missing 结束。仅重建失败的项目，重新检查 Monaco 中的草稿。
      const failed = [...servers].filter(([, info]) => unavailable(info));
      for (const [path] of failed) {
        servers.delete(path);
        const project = projects.forPath(path);
        if (project?.cfg?.path !== path) continue;
        void ensureStarted(path);
        window.bslDiagnostics?.recheckProject(project.workspaceId);
      }
    } catch (error) {
      status(error.message, true);
    } finally {
      installing = false;
      file.value = "";
      showServer();
      projects.processStarted();
    }
  }
  async function start(path, info) {
    do {
      if (servers.get(path) !== info) return "closed";
      const result = await rpc({action:"status", path, refresh:refreshRoots.delete(path)});
      if (servers.get(path) !== info) return "closed";
      Object.assign(info, result, {state: result.state || "failed"});
      if (!info.reported || info.state !== "starting") projects.processStarted();
      info.reported = true;
      if (info.state === "starting") {
        showServer();
        await new Promise(resolve => setTimeout(resolve, 1200));
      }
    } while (info.state === "starting");
    showServer();
    return info.state === "ready" && !info.diagnostics ? "unsupported" : info.state;
  }
  function resetProject(path, refresh = false) {
    const root = rootOf(path);
    servers.delete(root);
    if (refresh && root) refreshRoots.add(root);
    clearPreview();
  }
  function ensureStarted(path = configuration.path) {
    const problems = $("toggleProblems");
    if (!window.bslDiagnostics && problems) {
      problems.disabled = true;
      problems.textContent = tr("Диагностика недоступна");
      problems.title = tr("Не удалось загрузить диагностику BSL. Перечитайте выгрузку.");
    }
    const root = rootOf(path);
    if (!root) return Promise.resolve("failed");
    if (!servers.has(root)) {
      const info = {state:"starting"};
      servers.set(root, info);
      info.ready = start(root, info);
    }
    showServer();
    return servers.get(root).ready;
  }
  // 重新加载页面时 Monaco 不触发 dispose，旧草稿不能留在同一个语言服务中。
  window.addEventListener("pagehide", () => {
    for (const t of tabs) if (t.mode === "bsl" && t.model && t.support !== 0 && serverFor(t.path)?.state === "ready")
      void rpc({action:"close",path:t.path}, true);
  });
  function attach(t) {
    models.set(t.model,t);
    if (t.support === 0) {
      window.bslDiagnostics?.detach(t);
      if (!projects.forPath(t.path)?.data.delivery.error) void ensureStarted(t.path);
      return;
    }
    ensureStarted(t.path);
    if (window.bslDiagnostics) {
      window.bslDiagnostics.attach(t);
    } else {
      // 没有诊断面板时，补全等请求仍可能打开语言服务文档。
      t.model.onWillDispose(() => {
        if (serverFor(t.path)?.state === "ready") void rpc({action:"close",path:t.path});
      });
    }
  }
  function attachPreview(model, path) {
    models.set(model, { path, support: true, preview: true });
  }
  async function request(action,model,pos,token) {
    const t=models.get(model);
    const server=t && serverFor(t.path);
    if (!t || server?.state !== "ready" || token.isCancellationRequested) return;
    const locked = t.support === 0;
    if (locked && !["hover", "signatureHelp", "documentHighlight"].includes(action)) return;
    // 只读模块没有诊断订阅。借用预览缓冲区，让读端在请求结束时关闭文档或恢复草稿。
    const version=model.getVersionId();
    const {result}=await rpc({action,path:t.path,preview:t.preview || locked,text:model.getValue(),line:pos.lineNumber-1,character:pos.column-1});
    if (locked === (t.support === 0) && server===serverFor(t.path) && !model.isDisposed() && version===model.getVersionId() && !token.isCancellationRequested) return result;
  }
  function group(type, source) {
    return projects.contextGroup(type, source);
  }
  function children(owner) {
    return (owner?.children || []).filter(g=>["Attribute","Resource","Dimension","TabularSection","EnumValue"].includes(g.type)).flatMap(g=>g.children);
  }
  function standard(type) {
    const base=["Ссылка","ПометкаУдаления","ВерсияДанных"];
    if (type==="Document") return [...base,"Дата","Номер","Проведен"];
    if (type==="Catalog") return [...base,"Код","Наименование"];
    if (type==="Enum") return ["Ссылка","Порядок"];
    if (type==="InformationRegister") return ["Период","Регистратор","НомерСтроки","Активность"];
    if (type.endsWith("Register")) return ["Период","Регистратор","НомерСтроки","Активность",...(type==="AccumulationRegister"?["ВидДвижения"]:[])];
    return [];
  }
  const exported = /^[ \t]*(?:Асинх\s+|Async\s+)?(Функция|Процедура|Function|Procedure)\s+([\p{L}_][\p{L}\d_]*)\s*\(((?:[^()"/]|\/(?!\/)|"(?:""|[^"])*"|\/\/[^\n]*)*)\)\s*(Экспорт|Export)(?![\p{L}\d_])/dgimu;
  const openModel = module => tabs.find(t=>t.path===module.path && t.mode==="bsl")?.model;
  async function moduleText(module) {
    // 借用对象可能只有模块槽位而没有文件。document 能区分合法空模块和读取失败。
    if (module.parent?.extensionOrigin==="borrowed") return (await api("document",module.path)).text;
    return api("text",module.path);
  }
  async function exportsOf(module) {
    if(!module) return [];
    const text=openModel(module)?.getValue() ?? await moduleText(module);
    const methods=[];
    for (const hit of text.matchAll(exported)) {
      const args=hit[3].replace(/\/\/[^\n]*/g,"").replace(/\s+/g," ").trim();
      methods.push({label:hit[2],detail:hit[1]+" "+hit[2]+"("+args+") Экспорт",args,
        procedure:/^(Процедура|Procedure)$/i.test(hit[1])});
    }
    return methods;
  }
  const memberPattern=/([\p{L}\d_]+(?:\s*\.\s*[\p{L}\d_]+)*)\s*\.\s*$/u;
  const receiver = before => memberPattern.exec(before)?.[1].split(/\s*\.\s*/).map(key) || [];
  function methodOwner(chain, source) {
    if (chain.length===1) {
      const obj=group("CommonModule",source).find(n=>key(n.label)===chain[0]);
      if (obj) return {obj,file:"Module"};
    } else if (chain.length===2) {
      const collection=Object.keys(bslCollections).find(c=>key(c)===chain[0]);
      const obj=collection && group(bslCollections[collection],source).find(n=>key(n.label)===chain[1]);
      if (obj) return {obj,file:"ManagerModule"};
    }
  }
  function originalObject(obj) {
    if (obj.extensionOrigin!=="borrowed") return;
    const project=projects.forPath(obj.path)?.project;
    if (project?.kind!=="extension" || !project.owner) return;
    const base=projects.nodes.find(n=>n.workspaceId===project.owner);
    if (!base || base.error || !projects.isConfiguration(base)) return;
    return projects.objects(obj.kind,base).find(n=>key(n.label)===key(obj.label));
  }
  async function* modulesOf(obj,file) {
    // 树中同名的借用对象会遮住主配置对象，但扩展只覆盖自己声明的导出方法。
    for (const source of [obj,originalObject(obj)]) {
      if (!source) continue;
      const nodes=await expandMetadata(source);
      const module=nodes.find(n=>n.kind==="bsl" && n.path.endsWith("/"+file+".bsl"));
      if (module) yield module;
    }
  }

  // Monaco 的 Ctrl 悬停需要已注册的目标模型。仅保留一个临时预览，点击时才打开正式草稿。
  let preview;
  function clearPreview() {
    preview?.model.dispose();
    preview=undefined;
  }
  function localDefinitions(model,name) {
    return bslOutline(model).methods
      .filter(item=>item.kind!=="Область" && key(item.name)===key(name))
      .map(({line,column,name})=>({
        uri:model.uri,
        range:new monaco.Range(line,column,line,column+name.length),
      }));
  }
  function exportLocation(model,name) {
    for (const hit of model.getValue().matchAll(exported)) {
      if (key(hit[2])!==key(name)) continue;
      const {lineNumber,column}=model.getPositionAt(hit.indices[2][0]);
      return {uri:model.uri,range:new monaco.Range(lineNumber,column,lineNumber,column+hit[2].length)};
    }
  }
  function variableAt(model, line, name) {
    const {moduleScope, routines} = bslOutline(model);
    const local = routines.find(scope => scope.line <= line && line < scope.end);
    const outer = moduleScope.variables.get(name);
    return local?.variables.get(name) || (local && outer?.kind === "Присваивание" ? undefined : outer);
  }
  async function metadataAt(tab, chain, literal) {
    if (!literal && ["метаданные", "metadata"].includes(chain[0])) chain.shift();
    const [first, name, ...fields] = chain;
    if (!name && !literal) return group("CommonModule", tab.n).find(n => key(n.label) === first);
    const collection = Object.keys(bslCollections).find(c => key(c) === first);
    const types = {...queryModel.types, DataProcessor:"Обработка", Report:"Отчет"};
    const base = first?.replace(/(?:ссылка|объект|менеджер|наборзаписей|ref|object|manager|recordset)$/, "");
    const type = literal ? Object.keys(types).find(k => [key(k), key(types[k])].includes(base)) : bslCollections[collection];
    let obj = type && group(type, tab.n).find(n => key(n.label) === name);
    if (!literal && ["объект", "object", "этотобъект", "thisobject"].includes(first)) {
      if (tab.path.endsWith("/Ext/Form/Module.bsl") && ["этотобъект", "thisobject"].includes(first)) return;
      obj = pathOf(tab.n).find(n => n.top);
      fields.unshift(name);
    }
    if (!obj || !fields.length) return obj;
    for (const source of [obj, originalObject(obj)]) {
      if (!source) continue;
      await expandMetadata(source);
      const field = fields.reduce((node, id) => children(node).find(n => key(n.label) === id), source);
      if (field) return field;
    }
  }
  async function rowColumn(tab, line, before, variable, name) {
    const {model, formTab} = tab;
    // Only a direct iteration over a known tabular section establishes the row type.
    for (; line >= variable.line; line--) {
      const code = bslCodeLine(before ?? model.getLineContent(line));
      before = null;
      if (/^\s*(?:КонецЦикла|EndDo)(?=[;\s]|$)/iu.test(code)) return;
      if ([...code.matchAll(bslAssignment)].some(m => key(m[1]) === key(variable.name))) return;
      const loop = [...code.matchAll(bslLoop)].find(m => key(m[1]) === key(variable.name));
      if (!loop) continue;
      const tail = code.slice(loop.index + loop[0].length);
      const match = /^\s*(?:Из|In)\s+(?:([\p{L}_][\p{L}\d_]*)\s*\.\s*)?([\p{L}_][\p{L}\d_]*)\s+(?:Цикл|Do)\s*$/iu.exec(tail);
      if (!match || variableAt(model, line, key(match[1] || match[2]))) return;
      const receiver = key(match[1]);
      let owner = tab.n.parent;
      if (formTab) {
        await ensureLoaded(formTab);
        const attribute = formTab.doc.nodes.find(n => n.parent === "0" && n.kind === "Attribute" && key(n.name) === receiver);
        owner = attribute && formAttributeSource(formTab, attribute);
      } else if (!tab.path.endsWith("/ObjectModule.bsl") || !["","этотобъект","thisobject"].includes(receiver)) return;
      if (!owner) return;
      for (const source of [owner, originalObject(owner)]) {
        if (!source) continue;
        await expandMetadata(source);
        const section = children(source).find(n => n.kind === "TabularSection" && key(n.label) === key(match[2]));
        const column = children(section).find(n => key(n.label) === name);
        if (column) return column;
      }
      return;
    }
  }
  async function definition(model,pos,token) {
    const word=model.getWordAtPosition(pos);
    if (!word) return [];
    const line=model.getLineContent(pos.lineNumber);
    let before=line.slice(0,word.startColumn-1);
    if (pos.lineNumber > 1 && /^\s*\.?\s*$/.test(before)) {
      const previous = model.getLineContent(pos.lineNumber - 1);
      if (bslCodePrefix(previous) && (before.includes(".") || previous.trimEnd().endsWith(".")))
        before = previous + "\n" + before;
    }
    const literal=!bslCodePrefix(before);
    if (literal && (before.replace(/"[^"]*"/g, "").includes("//") ||
        bslLiteral.capture(model,monaco.Range.fromPositions(pos)).mode !== "literal")) return [];
    const member = before.trimEnd().endsWith(".");
    if (!literal && !member) {
      const local = localDefinitions(model,word.word);
      if (local.length) return local;
    }
    const chain=receiver(before);
    const tab=models.get(model);
    const call = /^\s*\(/.test(line.slice(word.endColumn-1));
    if (!literal && call && chain.length===1 && (["этотобъект","thisobject"].includes(chain[0]) ||
        (tab?.formTab && ["этаформа","thisform"].includes(chain[0]))))
      return localDefinitions(model,word.word);
    const shadow = !literal && variableAt(model, pos.lineNumber, chain[0] || key(word.word));
    const owner=!literal && !shadow && methodOwner(chain,tab?.n);
    const version=model.getVersionId();
    const project=tab && projects.forPath(tab.path);
    const server=tab && serverFor(tab.path);
    const stale=()=>token.isCancellationRequested || editor.getModel()!==model ||
      (tab && (projects.forPath(tab.path)!==project || server!==serverFor(tab.path))) ||
      model.isDisposed() || model.getVersionId()!==version;
    try {
      if (tab && (!member || chain.length) && (!call || literal)) {
        const node = shadow
          ? member && chain.length === 1 && await rowColumn(tab, pos.lineNumber, before, shadow, key(word.word))
          : await metadataAt(tab, [...chain, key(word.word)], literal);
        if (stale()) return [];
        if (node) {
          clearPreview();
          const target = monaco.editor.createModel(pathOf(node).filter(n => n.top || n.owner)
            .map(n => n.label).join("."), "plaintext");
          preview = {node, model:target};
          return [{uri:target.uri, range:target.getFullModelRange()}];
        }
      }
      if (literal) return [];
      if (!member && shadow && group("CommonModule",tab?.n).some(n => key(n.label) === key(word.word)))
        return [{uri:model.uri, range:new monaco.Range(shadow.line,shadow.column,shadow.line,shadow.column+shadow.name.length)}];
      if (!owner) {
        if (token.usages || (member && chain.length !== 1)) return [];
        const variable = member ? chain[0] : key(word.word);
        const expression = variable && chain.length <= 1 &&
          lastAssignment(model, pos.lineNumber, before, variable);
        const type = expression && /^(?:Новый|New)\s+([\p{L}_][\p{L}\d_]*)/iu.exec(expression)?.[1];
        if (member && shadow && !type) return [];
        const name = !member && type ? type : word.word;
        const constructor = !member && (type || /(?:^|[^\p{L}\d_])(?:Новый|New)\s+$/iu.test(before));
        const kind = member ? "" : constructor ? "type" : "global";
        const help = await syntaxHelp.definition(name, member ? type || variable : "", kind);
        if (!help || stale()) return [];
        clearPreview();
        const target = monaco.editor.createModel(help.text, "plaintext");
        preview = {help, model:target};
        return [{uri:target.uri, range:target.getFullModelRange()}];
      }
      for await (const module of modulesOf(owner.obj,owner.file)) {
        if (stale()) return [];
        let target=openModel(module) ?? (preview?.module===module ? preview.model : undefined);
        if (!target) {
          const text=await moduleText(module);
          if (stale()) return [];
          if (!text) continue;
          clearPreview();
          target=monaco.editor.createModel(text,"plaintext");
          preview={module,model:target};
        }
        const location=exportLocation(target,word.word);
        if (location) return [location];
      }
      return [];
    } catch {
      return [];
    }
  }
  async function goToDefinition() {
    const model = editor.getModel();
    const [place] = await definition(model, editor.getPosition(), {});
    if (editor.getModel() !== model) return;
    if (!place) return status(tr("Определение не найдено"), true);
    if (place.uri === model.uri) jumpLine(place.range.startLineNumber, place.range.startColumn);
    else await openDefinition(editor, place.uri, place.range);
  }
  async function usageTarget() {
    const model = editor.getModel(), pos = editor.getPosition();
    const [place] = await definition(model, pos, {usages:true});
    if (!place || editor.getModel() !== model) return;
    const target = monaco.editor.getModel(place.uri);
    if (!target) return;
    if (target === preview?.model && preview.node) return preview.node;
    const module = target === preview?.model ? preview.module : models.get(target)?.n;
    const method = module && model.getWordAtPosition(pos)?.word;
    if (method && (target !== model || localDefinitions(model,method).length)) return {module,method};
  }
  async function openDefinition(source,uri,selection) {
    const target=monaco.editor.getModel(uri);
    if (source!==editor || !target || target===source.getModel() || !selection) return false;
    if (target === preview?.model && preview.node) {
      const node = preview.node;
      const owner = node.owner ? pathOf(node).find(n => n.path === node.owner) : node;
      const tab = await show(owner, "object", false, node.ref);
      if (tab?.ready && active === tab && !panelDock.editorZoomed?.()) await showInTree(node);
      return true;
    }
    if (target === preview?.model && preview.help) {
      await syntaxHelp.open(preview.help.text, preview.help.version, preview.help.kind);
      return true;
    }
    const module=target===preview?.model ? preview.module : models.get(target)?.n;
    if (!module) return false;
    const pos=monaco.Range.isIRange(selection) ? monaco.Range.getStartPosition(selection) : selection;
    const name=target.getWordAtPosition(pos)?.word;
    if (!name) return false;
    const tab=await show(module);
    if (active!==tab || !tab?.ready) return true;
    // 悬停后文件可能已改变，按实际打开的版本重新定位。
    const location=exportLocation(tab.model,name);
    if (location) jumpLine(location.range.startLineNumber,location.range.startColumn);
    else status(tr("Не найдено определение «{name}»", { name: (name) + "" }),true);
    return true;
  }
  const selectionTypes = {
    Catalog: "СправочникВыборка",
    Document: "ДокументВыборка",
    DocumentJournal: "ЖурналДокументовВыборка",
    InformationRegister: "РегистрСведенийВыборка",
    AccumulationRegister: "РегистрНакопленияВыборка",
    AccountingRegister: "РегистрБухгалтерииВыборка",
    CalculationRegister: "РегистрРасчетаВыборка",
    ChartOfAccounts: "ПланСчетовВыборка",
    ChartOfCharacteristicTypes: "ПланВидовХарактеристикВыборка",
    ChartOfCalculationTypes: "ПланВидовРасчетаВыборка",
    ExchangePlan: "ПланОбменаВыборка",
    BusinessProcess: "БизнесПроцессВыборка",
    Task: "ЗадачаВыборка",
  };
  const hierarchical = new Set(["Catalog","ChartOfAccounts","ChartOfCharacteristicTypes"]);
  const scopeBoundary = /^\s*(?:(?:Асинх|Async)\s+)?(?:Процедура|Функция|КонецПроцедуры|КонецФункции|Procedure|Function|EndProcedure|EndFunction)(?![\p{L}\d_])/iu;
  const selectionCall = /^([\p{L}_]+)\s*\.\s*([\p{L}\d_]+)\s*\.\s*(Выбрать(?:Иерархически|ПоСсылкам|ПоРегистратору)?)\s*\(/iu;

  function lastAssignment(model, line, before, variable) {
    const tail = [];
    for (; line > 0; line--) {
      const text = before ?? model.getLineContent(line);
      before = null;
      if (scopeBoundary.test(text)) return;
      const code = bslCodeLine(text);
      const matches = [...code.matchAll(bslAssignment)];
      for (const match of matches.reverse()) {
        if (key(match[1]) !== variable) continue;
        return [code.slice(match.index + match[0].length), ...tail.reverse()].join(" ").split(";", 1)[0].trim();
      }
      if (code.includes(";")) tail.length = 0;
      tail.push(code.split(";", 1)[0]);
    }
  }
  // 分析器只返回通用的“СправочникВыборка”，需要用当前作用域最后一次赋值找回具体元数据。
  function selectionOwner(model, line, before, variable, source) {
    const expr = lastAssignment(model, line, before, variable);
    if (!expr) return;
    const call = selectionCall.exec(expr);
    if (!call) return;
    let depth = 1;
    for (let i = call[0].length; i < expr.length; i++) {
      if (expr[i] === "(") depth++;
      if (expr[i] === ")" && --depth === 0 && i !== expr.length - 1) return;
    }
    if (depth) return;
    const collection = Object.keys(bslCollections).find(c => key(c) === key(call[1]));
    const kind = bslCollections[collection];
    if (!selectionTypes[kind]) return;
    const method = key(call[3]);
    if (method === "выбратьиерархически" && !hierarchical.has(kind)) return;
    if (method === "выбратьпорегистратору" && !kind.endsWith("Register")) return;
    if (method === "выбратьпоссылкам" && (kind.endsWith("Register") || kind === "DocumentJournal")) return;
    return group(kind, source).find(n => key(n.label) === key(call[2]));
  }
  async function selectionMembers(obj, add) {
    const k = monaco.languages.CompletionItemKind;
    const kind = obj.kind;
    const detail = selectionTypes[kind] + "." + obj.label;
    add("Следующий", k.Method, detail + " · Булево", "", "01_");
    if (!kind.endsWith("Register")) add("ПолучитьОбъект", k.Method, detail, "", "02_");
    if (kind === "InformationRegister") add("ПолучитьМенеджерЗаписи", k.Method, detail, "", "02_");
    if (hierarchical.has(kind)) add("УровеньВВыборке", k.Method, detail + " · Число", "", "02_");
    const fields = standard(kind);
    if (kind === "Catalog") fields.push("Родитель","Владелец","ЭтоГруппа","Предопределенный","ИмяПредопределенныхДанных");
    for (const name of fields) add(name, k.Property, detail);
    await expandMetadata(obj);
    for (const field of children(obj)) add(field.label, k.Field, field.dataType || field.tip || detail);
  }
  async function members(t,before,add,model,line) {
    const k=monaco.languages.CompletionItemKind;
    const chain=receiver(before);
    if(!chain.length && before.trimEnd().endsWith(".")) return;
    const [first]=chain;
    if (chain.length === 1) {
      const source = selectionOwner(model, line, before.replace(memberPattern, ""), first, t.n);
      if (source) return selectionMembers(source, add);
    }
    const methods=async (obj,file)=>{
      const seen=new Set();
      for await (const module of modulesOf(obj,file)) {
        for (const method of await exportsOf(module)) {
          const name=key(method.label);
          if (seen.has(name)) continue;
          seen.add(name);
          add(method.label,k.Method,method.detail,method.args);
        }
      }
    };
    const target=methodOwner(chain,t.n);
    if (target) {
      await methods(target.obj,target.file);
      if (target.obj.kind==="Enum") for (const v of children(target.obj)) add(v.label,k.EnumMember,target.obj.label);
      return;
    }
    const form=t.formTab;
    let owner=t.n.parent;
    const isObject=/\/(ObjectModule|RecordSetModule|ValueManagerModule)\.bsl$/i.test(t.path);
    const isForm=form && ["этаформа","этотобъект","thisobject","thisform"].includes(first);
    if (form) {
      // A debugger expression can have a source without an open tab to watch for changes.
      if (form.mode === "form") await ensureLoaded(form);
      const doc=form.doc || await api("document",form.path);
      const attribute = chain[isForm ? 1 : 0];
      const bound = attribute && doc.nodes.find(n => n.kind === "Attribute" && n.parent === "0" && key(n.name) === attribute);
      if (bound) {
        owner = formAttributeSource(form, bound);
        if (!owner) return;
        await expandMetadata(owner);
      } else {
        if (attribute && !["элементы","elements","команды"].includes(attribute)) return;
        const elements = ["элементы","elements"].includes(attribute);
        const commands = attribute === "команды";
        for (const n of doc.nodes) {
          if ((elements && n.group==="Элементы") || (commands && n.kind==="Command") ||
              (!attribute && n.kind==="Attribute" && n.parent==="0"))
            add(n.name,k.Field,n.props.find(p=>p.key==="Type")?.value || tr(n.group));
        }
        if (!attribute) for (const label of ["Элементы","Команды","Параметры","Модифицированность"])
          add(label,k.Property,tr("Форма"));
        return;
      }
    }
    if (!owner || (!form && !isObject)) return;
    const self = ["этотобъект","thisobject"].includes(first);
    if (owner.kind === "Document" && isObject) {
      const records = ["Движения", "RegisterRecords"];
      if (!first || (self && chain.length === 1)) {
        for (const label of records) add(label, k.Property, owner.label);
      } else if (chain.length === (self ? 2 : 1) && records.some(label => key(label) === chain.at(-1)) &&
                 !variableAt(model, line, first)) {
        for await (const module of modulesOf(owner, "ObjectModule"))
          for (const name of module.registerRecords || []) add(name, k.Field, owner.label);
        return;
      }
    }
    const own = !!form || self || first === "ссылка";
    if (first && !own) return;
    let data=owner;
    for (const name of chain.slice(isForm?2:1)) {
      data=children(data).find(n=>key(n.label)===name);
      if(!data) return;
    }
    if (data===owner) {
      for(const name of standard(owner.kind)) add(name,k.Property,owner.label);
      if(own && first!=="ссылка") await methods(owner,"ObjectModule");
    }
    for(const n of children(data)) add(n.label,k.Field,n.dataType || n.tip || n.label);
  }
  async function expandMetadata(obj) {
    if (obj.children) return obj.children;
    const project=projects.forPath(obj.path);
    const revision=project?.data.delivery.revision;
    obj.pending ??= api("branch",obj.path).finally(()=>obj.pending=null);
    const branch = await obj.pending;
    if (!obj.children) {
      if (revision!==project?.data.delivery.revision) return expandMetadata(obj);
      obj.children = link(branch.children,obj);
      obj.stamp = branch.stamp;
    }
    return obj.children;
  }
  const markup=d=>({value:typeof d==="string"?d:d?.value || "",isTrusted:false,supportHtml:false});
  function prioritizeVariables(model, line, column, word, suggestions, range) {
    const { moduleScope, routines } = bslOutline(model);
    const local = routines.find(scope => scope.line <= line && line < scope.end);
    // 分析器可能漏掉模块正文的隐式变量。合并完成后按作用域覆盖同名模块和模板。
    function include(scope, priority) {
      for (const [id, variable] of scope.variables) {
        const {name, kind} = variable;
        if (variable.line > line || (variable.line === line && variable.column >= column)) continue;
        if (local && scope === moduleScope && kind === "Присваивание") continue;
        const old = suggestions.get(id);
        const typed = old?.kind === monaco.languages.CompletionItemKind.Variable;
        // Monaco 先比较大小写匹配分数，再比较 sortText。匹配用输入的大小写，插入用声明的拼写。
        const filterText = word && id.startsWith(key(word)) ? word + name.slice(word.length) : name;
        suggestions.set(id, {
          label: name, insertText: name, filterText, kind: monaco.languages.CompletionItemKind.Variable,
          detail: (typed && old.detail) || (kind === "Параметр" ? tr("Параметр") : tr("Переменная")) + " · " + variable.line,
          documentation: typed ? old.documentation : undefined, sortText: priority + id, range,
        });
      }
    }
    include(moduleScope, "!1_");
    if (local) include(local, "!0_");
  }
  function attachExpression(model, readContext) {
    let cached, source;
    expressions.set(model, () => {
      const context = readContext();
      const tab = tabs.find(t => t.path === context.path && t.mode === "bsl");
      // 常驻的表达式输入框会跨模块切换，不能复用已关闭标签页的模型。
      if (!cached?.valid() || cached.path !== context.path || cached.openModel !== tab?.model) {
        source?.dispose();
        cached = context;
        cached.openModel = tab?.model;
        cached.tab = (async () => {
          if (!context.path) return;
          if (tab?.model) return tab;
          // A frame can outlive its tab. Read the module without activating it or starting diagnostics.
          const n = await resolveFileNode(context.path) || { path: context.path, workspaceId: projects.forPath(context.path)?.workspaceId };
          const text = await moduleText(n);
          if (cached !== context || !context.valid() || model.isDisposed()) return;
          source = monaco.editor.createModel(text, "plaintext");
          const form = n.parent && isForm(n.parent) && n.parent.children.find(c => c.kind === "xml");
          return { n, path: n.path, model: source, formTab: form && { n: n.parent, path: form.path, changes: {} } };
        })().catch(() => undefined);
      }
      return { ...context, tab: cached.tab };
    });
    model.onWillDispose(() => source?.dispose());
  }

  // Only a literal path can be inspected while typing, e.g. Items[0].Price.
  const inspectable = /(?:^|[,(=+*/%<>-])\s*([\p{L}_][\p{L}\d_]*(?:\s*(?:\.\s*[\p{L}_][\p{L}\d_]*|\[\s*\d+\s*\]))*)\s*$/u;
  function inspectionPath(before) {
    const match = inspectable.exec(before);
    if (!match) return;
    const chain = match[1].match(/[\p{L}_][\p{L}\d_]*|\d+/gu).map(s => /^\d/.test(s) ? Number(s) : s);
    if (chain.some(part => typeof part === "number" && !Number.isSafeInteger(part))) return;
    return chain;
  }
  async function expressionMembers(scope, before) {
    if (!/\.\s*$/.test(before)) return;
    const chain = inspectionPath(before.replace(/\.\s*$/, ""));
    if (!chain) return;
    const local = chain.length === 1 && scope.locals.find(v => key(v.name) === key(chain[0]));
    const result = await scope.properties(chain).catch(() => undefined);
    if (!scope.valid()) return;
    const type = result?.type || local?.type;
    const members = await syntaxHelp.typeMembers(type, scope.path).catch(() => []);
    return { type, members, fields: result?.values || [] };
  }

  function wordExtended(model, {lineNumber, column}, original) {
    if (lineNumber > model.getLineCount()) return false;
    const current = model.getLineContent(lineNumber);
    const extra = current.length - original.length;
    const offset = column - 1;
    return extra > 0 && current.startsWith(original.slice(0, offset)) &&
      current.endsWith(original.slice(offset)) && /^[\p{L}\d_]+$/u.test(current.slice(offset, offset + extra));
  }

  async function complete(model,position,context,token) {
    const scope = expressions.get(model)?.();
    const version=model.getVersionId();
    const {startColumn,word}=model.getWordUntilPosition(position);
    const original=model.getLineContent(position.lineNumber);
    const before=original.slice(0,startColumn-1);
    const dot=before.trimEnd().endsWith(".");
    if (!bslCodePrefix(before)) return {suggestions:[]};
    const t = scope ? await scope.tab : models.get(model);
    const server = t && serverFor(t.path);
    const cancelled = () => model.isDisposed() || token.isCancellationRequested || (!scope && t?.support === 0) ||
      (t && server !== serverFor(t.path)) ||
      (scope && (!scope.valid() || t?.model?.isDisposed()));
    if (cancelled() || model.getVersionId() !== version || (scope?.requireSource && !t)) return {suggestions:[]};
    const local=bslCompletions(model,position,t?.n).suggestions;
    if (!t && !scope) return {suggestions:local};
    const source = t?.model || model;
    const line = scope ? Math.min(scope.line || 1, source.getLineCount()) : position.lineNumber;
    const range=new monaco.Range(position.lineNumber,startColumn,position.lineNumber,position.column);
    const kinds=monaco.languages.CompletionItemKind;
    const suggestions=new Map(local.filter(v=>!scope || v.kind!==kinds.Snippet).map(v=>[key(v.label),v]));
    function add(label,kind,detail,args,priority="10_") {
      if (!label) return;
      const entry={label,kind,detail,range,insertText:label,sortText:priority+label};
      if (args!=null) {
        entry.insertText=label+(args?"($0)":"()");
        entry.insertTextRules=monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet;
        if(args) entry.command={id:"editor.action.triggerParameterHints",title:tr("Параметры", {}, "parameters")};
      }
      suggestions.set(key(label),entry);
    }
    const response=scope ? null : request("completion",model,position,token);
    const runtime = scope && dot && expressionMembers(scope, before);
    if(!dot) {
      for(const n of group("CommonModule",t?.n)) if (!word || key(n.label).includes(key(word))) add(n.label,kinds.Module,tr("Общий модуль"));
      if (scope && t) for (const method of bslOutline(source).methods) {
        if (method.kind !== "Область") add(method.name, kinds.Method, tr(method.kind) + " · " + method.line, true);
      }
    }
    try {if (t) await members(t,before,add,source,line);} catch { /* Incomplete export: keep server results. */ }
    const inspected = await runtime;
    const result=await response;
    if (cancelled()) return {suggestions:[]};
    if (model.getVersionId() !== version) {
      // Monaco waits for this list while the word grows. A nonempty incomplete list
      // asks it to fetch the current word without using the late analyzer reply.
      if (!scope && !dot && word && wordExtended(model, position, original))
        return {suggestions:local, incomplete:true};
      return {suggestions:[]};
    }
    if (inspected) {
      for (const item of inspected.members) {
        if (!suggestions.has(key(item.name)))
          add(item.name, item.method ? kinds.Method : kinds.Property, inspected.type, item.method || null);
      }
      for (const row of inspected.fields) add(row.name, kinds.Field, row.type, null, "00_");
    }
    const mapping={2:kinds.Method,3:kinds.Function,4:kinds.Constructor,5:kinds.Field,6:kinds.Variable,7:kinds.Class,9:kinds.Module,10:kinds.Property,13:kinds.Enum,14:kinds.Keyword,15:kinds.Snippet,20:kinds.EnumMember,21:kinds.Constant};
    for (const item of result?.items || result || []) {
      const name=key(item.label);
      if (suggestions.get(name)?.kind===kinds.Snippet) continue;
      const entry={label:item.label,kind:mapping[item.kind]??kinds.Text,detail:item.detail,
        documentation:markup(item.documentation),insertText:item.textEdit?.newText ?? item.insertText ?? item.label,
        filterText:item.filterText,sortText:item.sortText || "20_"+item.label,range};
      // Monaco always accepts a snippet on Enter, even when it is just the word already typed.
      if (item.insertTextFormat===2 && !/^\p{L}+$/u.test(entry.insertText))
        entry.insertTextRules=monaco.languages.CompletionItemInsertTextRule.InsertAsSnippet;
      if(item.command?.command==="editor.action.triggerParameterHints") entry.command={id:item.command.command,title:tr("Параметры", {}, "parameters")};
      suggestions.set(name,entry);
    }
    if (!dot && t) prioritizeVariables(source, line, scope ? 1 : startColumn, word, suggestions, range);
    if (!dot && scope) for (const v of scope.locals) {
      if (v.type !== "Ошибка") add(v.name, kinds.Variable, v.type, null, "!0_");
    }
    return {suggestions:Array.from(suggestions.values()),incomplete:!dot};
  }
  async function highlights(model, pos, token) {
    const t = models.get(model);
    if (t?.support !== 0 || !serverFor(t.path)?.documentHighlight || !model.getWordAtPosition(pos)) return;
    const hits = await request("documentHighlight", model, pos, token);
    if (!hits?.length) return;
    const {Text, Read, Write} = monaco.languages.DocumentHighlightKind;
    return hits.map(({range: {start, end}, kind}) => ({
      range: new monaco.Range(start.line + 1, start.character + 1, end.line + 1, end.character + 1),
      kind: kind === 3 ? Write : kind === 2 ? Read : Text,
    }));
  }
  async function hover(model,pos,token) {
    const tab = models.get(model);
    if (tab && window.debugTools?.pausedAt(tab)) {
      const result = await debugHover(tab, model, pos, token);
      if (result || token.isCancellationRequested || model.isDisposed()) return result;
    }
    const answer=await request("hover",model,pos,token);
    if(!answer?.contents) return;
    return {contents:[answer.contents].flat().map(markup)};
  }
  async function debugHover(tab, model, pos, token) {
    const word = model.getWordAtPosition(pos);
    if (!word || !/^[\p{L}_]/u.test(word.word)) return;
    const line = bslCodeLine(model.getLineContent(pos.lineNumber));
    const end = word.endColumn - 1;
    if (line.slice(word.startColumn - 1, end) !== word.word || /^\s*\(/.test(line.slice(end))) return;
    const member = /\.\s*$/.test(line.slice(0, word.startColumn - 1));
    const path = member ? inspectionPath(line.slice(0, end)) : [word.word];
    if (!path) return;
    const version = model.getVersionId();
    const valid = () => !token.isCancellationRequested && !model.isDisposed() &&
      model.getVersionId() === version && debugTools.pausedAt(tab);
    const value = await debugTools.hoverValue(path, valid).catch(() => undefined);
    if (value === undefined || !valid()) return;
    const range = new monaco.Range(pos.lineNumber, word.startColumn, pos.lineNumber, word.endColumn);
    // Indent every line as code so 1C strings cannot introduce Markdown or links.
    const text = (word.word + " = " + value).replace(/\r\n?/g, "\n").replace(/^/gm, "    ");
    return { range, contents: [markup(text)] };
  }
  async function signature(model,pos,token) {
    const answer=await request("signatureHelp",model,pos,token);
    if(!answer?.signatures?.length) return;
    return {dispose(){},value:{activeSignature:answer.activeSignature??0,activeParameter:answer.activeParameter??0,
      signatures:answer.signatures.map(s=>({label:s.label,documentation:markup(s.documentation),
        parameters:(s.parameters||[]).map(p=>({label:p.label,documentation:markup(p.documentation)}))}))}};
  }
  return {get installing() { return installing; },details,actionLabel,attach,attachPreview,attachExpression,complete,hover,signature,highlights,group,children,standard,expandMetadata,exportsOf,definition,goToDefinition,usageTarget,openDefinition,clearPreview,rpc,resetProject,ensureStarted,showServer,engineName};
})();

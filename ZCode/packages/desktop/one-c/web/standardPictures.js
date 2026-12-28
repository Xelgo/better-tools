// BetterTools artwork. Each symbol uses the same 20-unit grid, including action badges.
// Only the bilingual identifiers come from PictureLib. No platform resources are loaded.
window.standardPictures = (() => {
  const blue = "#317ac0", sky = "#d9edff", ink = "#416681", mint = "#cbf4e5";
  const green = "#159761", red = "#df4853", gold = "#e59c1c", gray = "#8796a6", purple = "#8462cb";
  const paper = "#fff", yellow = "#ffdf81";
  const path = (d, stroke = ink, fill = "none", width = 1.7) =>
    `<path d="${d}" stroke="${stroke}" fill="${fill}" stroke-width="${width}"/>`;
  const fill = (d, color) => path(d, "none", color);
  const dot = (x, y, r, color, edge = "none") =>
    `<circle cx="${x}" cy="${y}" r="${r}" fill="${color}" stroke="${edge}" stroke-width="1.5"/>`;
  const box = (x, y, w, h, color = sky, edge = ink, r = 1.6) =>
    `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${color}" stroke="${edge}" stroke-width="1.5" rx="${r}"/>`;
  const rotate = (art, angle) => `<g transform="rotate(${angle} 10 10)">${art}</g>`;
  const inset = (art, size, x = 0, y = 0) => `<g transform="translate(${x} ${y}) scale(${size / 20})">${art}</g>`;
  const label = (text, color = blue, size = 14) =>
    `<text stroke="none" x="10" y="10.5" font-family="Arial,sans-serif" font-weight="bold" font-size="${size}" fill="${color}" text-anchor="middle" dominant-baseline="central">${text}</text>`;
  const arrow = (angle, color = blue) => rotate(path("M10 17V3M4 9l6-6 6 6", color, "none", 3), angle);
  const plus = path("M10 4v12M4 10h12", paper, "none", 3);
  const tick = (color = green) => path("M3 10l5 5L17 5", color, "none", 3);
  const cross = (color = red) => path("M4.5 4.5l11 11m0-11-11 11", color, "none", 3);
  const round = (art, color) => dot(10, 10, 9, color) + inset(art, 16, 2, 2);
  const add = round(plus, green), remove = round(cross(paper), red), ok = round(tick(paper), green);
  const slash = path("M3 17L17 3", paper, "none", 4) + path("M3 17L17 3", red, "none", 2.3);
  const badge = (art, mark) => inset(art, 17) + dot(14.5, 14.5, 5.5, paper) + inset(mark, 11, 9, 9);
  const stack = art => inset(art, 15, 4, 0) + inset(art, 15, 0, 5);
  const file = path("M4 2h8l4 4v12H4z", ink, paper) + path("M12 2v4h4M7 9h6m-6 3h6m-6 3h4", blue, "none", 1.4);
  const list = box(2, 2, 16, 16, paper) + path("M8 6h7M8 10h7M8 14h7", ink) + path("M5 6h.2M5 10h.2M5 14h.2", green, "none", 2.5);
  const grid = box(2, 3, 16, 14, paper) + fill("M3 4h14v4H3z", sky) + path("M2 8h16M2 12.5h16M7 8v9m5-9v9", blue, "none", 1.4);
  const folder = path("M2 16V4h6l2 2h8v10z", "#b57820", yellow) + path("M3 9h14", paper);
  const windowBox = box(2, 3, 16, 14, paper) + path("M2 7h16M5 5h.3", blue);
  const disk = path("M3 2h11l3 3v13H3z", ink, blue) + fill("M6 2h7v5H6zM6 11h8v6H6z", paper) + path("M11 3v2M8 14h4", ink);
  const pencil = path("M3 17l1-5L14 2l4 4L8 16z", ink, mint) + path("M5 12l3 3M12 5l3 3", green, "none", 2.3);
  const lens = dot(8, 8, 5.7, sky, blue) + path("M12.5 12.5L17.5 17.5", ink, "none", 3);
  const clock = dot(10, 10, 8, paper, blue) + path("M10 5v5l4 2", ink, "none", 2);
  const calendar = box(2, 4, 16, 14, paper) + path("M2 8h16M6 2v4m8-4v4", blue, "none", 2) + path("M6 11h1m3 0h1m3 0h.1M6 14h1m3 0h1", ink);
  const calc = box(4, 2, 12, 16, paper) + box(6, 4, 8, 4, sky, "none", 1) + path("M7 11h.1m3 0h.1m3 0h.1M7 14h.1m3 0h.1m3 0h.1", ink, "none", 2);
  const refresh = path("M16.5 8A7 7 0 1 0 16 14M17 3v5h-5", green, "none", 2.5);
  const turn = path("M15 5a7 7 0 1 0 1 9M16 2v5h-5", blue, "none", 2);
  const undo = path("M8 3L2 9l6 6M3 9h8q6 0 6 7", blue, "none", 2.4);
  const play = fill("M5 2l13 8-13 8z", green);
  const starPath = "M10 1.7l2.6 5.4 5.9.8-4.3 4.2 1 5.9-5.2-2.8L4.8 18l1-5.9L1.5 8l5.9-.9z";
  const star = path(starPath, gold, yellow);
  const flag = color => path("M4 18V2") + path("M5 3q4-2 7 0l5 1-2 3 2 3q-4 1-7-1L5 10z", color, color);
  const boxes = n => [0, 1, 2, 3].map(i => box(2 + i % 2 * 9, 11 - Math.floor(i / 2) * 9, 6.8, 6.8, i < n ? blue : paper, i < n ? blue : gray, 1)).join("");
  const pie = n => dot(10, 10, 8, paper, blue) + fill("M10 10V2A8 8 0 " + (n===3 ? 1 : 0) + " 1 " + ["","18 10","10 18","2 10"][n] + "Z", blue);
  const person = dot(10, 6, 3.6, yellow, ink) + path("M3 17q0-6 7-6t7 6z", ink, sky);
  const chat = path("M2 4h16v10h-3v4l-5-4H2z", blue, sky) + path("M6 9h.1M10 9h.1M14 9h.1", blue, "none", 2);
  const bell = path("M3 14l2-3V8a5 5 0 0 1 10 0v3l2 3zM8 17q2 2 4 0M10 2v1", ink, yellow);
  const eye = path("M1.5 10Q10-3 18.5 10Q10 23 1.5 10z", blue, paper) + dot(10, 10, 3.3, ink);
  const globe = dot(10, 10, 8, sky, blue) + path("M2 10h16M10 2q-7 8 0 16 7-8 0-16", blue, "none", 1.4);
  const link = path("M8 6l3-3a4 4 0 0 1 6 6l-3 3M6 8l-3 3a4 4 0 0 0 6 6l3-3M7 13l6-6", blue, "none", 2.1);
  const gear = path("M10 2v16M2 10h16M4 4l12 12M4 16L16 4", ink, "none", 3) + dot(10, 10, 6, sky, ink) + dot(10, 10, 2.7, paper, blue);
  const db = path("M3 5c0-4 14-4 14 0v10c0 4-14 4-14 0z", blue, sky) + path("M3 5c0 4 14 4 14 0M3 10c0 4 14 4 14 0", blue);
  const cube = path("M10 1.5l8 4.5v8l-8 4.5L2 14V6z", ink, sky) + path("M2 6l8 4 8-4m-8 4v8", blue);
  const filter = path("M2 3h16l-6 7v5l-4 2v-7z", blue, sky);
  const tree = path("M5 4v11h6M5 9h6") + box(2, 1, 6, 5, yellow, gold) + box(11, 6, 7, 5) + box(11, 13, 7, 5);
  const branch = path("M10 5v4M4 14V9h12v5") + box(6, 1, 8, 5) + dot(4, 15, 3, green) + dot(16, 15, 3, gold);
  const bars = box(2, 8, 4, 9, blue, "none", 1) + box(8, 2, 4, 15, green, "none", 1) + box(14, 6, 4, 11, gold, "none", 1);
  const printer = box(5, 2, 10, 8, paper) + box(2, 7, 16, 8) + box(5, 11, 10, 7, paper) + path("M8 14h4M14 9h1", blue);
  const magic = path("M3 17L13 7", purple, "none", 3) + path("M6 2v5M3.5 4.5h5M15 11v6m-3-3h6M15 2v2m-1-1h2", gold, "none", 2);
  const choice = list + path("M10 9l8 4-4 1-1 4z", ink, yellow);
  const dots = dot(4, 10, 1.8, ink) + dot(10, 10, 1.8, ink) + dot(16, 10, 1.8, ink);
  const open = box(2, 7, 11, 11, paper) + box(7, 2, 11, 11) + path("M8 12l4-4m-4 1v3h3", green);
  const padlock = path("M6 9V6a4 4 0 0 1 8 0v3") + box(3, 9, 14, 9, yellow) + path("M10 12v3");
  const cloud = path("M5 16a4 4 0 0 1-1-8 6 6 0 0 1 12 1 3.5 3.5 0 0 1 0 7z", blue, sky);
  const sort = path("M2 5h7M2 10h5M2 15h3", ink, "none", 2.2);
  const sortArrow = angle => sort + inset(arrow(angle), 14, 7, 3);
  const type = path("M4 6V4h12v2m-6-2v12m-3 0h6", ink, "none", 2.4);
  const lineBreak = grid + path("M1 10h18", paper, "none", 4) + path("M2 10h3m3 0h4m3 0h3", purple);
  const settings = badge(grid, gear);
  const query = badge(grid, magic);
  const temp = grid + path("M3 6h14", gold, "none", 3);
  const disabled = art => `<g opacity=".75">${art.replace(/#[a-f0-9]{6}/gi, c => c === paper ? c : gray)}</g>`;
  const journal = box(3, 2, 14, 16, mint) + path("M6 2v16M9 6h5M9 10h4", green);
  const info = round(label("i", paper, 18), blue), question = round(label("?", paper, 17), purple);
  const check = box(2, 2, 16, 16, paper) + inset(tick(), 16, 2, 2);
  const layers = path("M2 13l8 4 8-4M2 10l8 4 8-4", green) + path("M2 6l8-4 8 4-8 4z", green, mint);
  const calendarDay = calendar + box(9, 10, 5, 5, red, "none", 1);
  const report = inset(file, 18, 1) + inset(bars, 13, 6, 6);
  const task = badge(file, tick());
  const exchange = badge(db, refresh);
  const timeline = path("M3 3v14h15") + path("M7 5h5m-2 4h6m-9 4h2", blue, "none", 2.5);
  const envelope = box(2, 4, 16, 12) + path("M3 5l7 6 7-6", blue);
  const reportOptions = badge(report, gear);
  const fx = label("ƒx", purple);
  const note = badge(grid, chat);
  const tableGroup = badge(grid, branch);

  // Canonical XML name, localized search name, drawing.
  const entries = {
    AccountingRegister: ["РегистрБухгалтерии", badge(grid, label("T"))],
    AccumulationRegister: ["РегистрНакопления", badge(grid, round(label("+", paper, 18), gold))],
    ActivateTask: ["АктивироватьЗадачу", badge(file, play)],
    ActiveUsers: ["АктивныеПользователи", badge(person, windowBox)],
    AddListItem: ["ДобавитьЭлементСписка", add],
    AddToFavorites: ["ДобавитьВИзбранное", badge(star, add)],
    AppearanceBoxesEmpty: ["ОформлениеКвадратыПустые", boxes(0)],
    AppearanceBoxesFilled: ["ОформлениеКвадратыЗаполненные", boxes(4)],
    AppearanceBoxesOneFilled: ["ОформлениеКвадратыЗаполненныеОдин", boxes(1)],
    AppearanceBoxesThreeFilled: ["ОформлениеКвадратыЗаполненныеТри", boxes(3)],
    AppearanceBoxesTwoFilled: ["ОформлениеКвадратыЗаполненныеДва", boxes(2)],
    AppearanceCheckBox: ["ОформлениеФлажок", tick()],
    AppearanceCheckIcon: ["ОформлениеЗнакФлажок", ok],
    AppearanceCircleBlack: ["ОформлениеКругЧерный", dot(10, 10, 8, "#353b47", gray)],
    AppearanceCircleEmpty: ["ОформлениеКругПустой", dot(10, 10, 8, paper, blue)],
    AppearanceCircleFilled: ["ОформлениеКругЗаполненный", dot(10, 10, 8, blue)],
    AppearanceCircleGreen: ["ОформлениеКругЗеленый", dot(10, 10, 8, green)],
    AppearanceCircleOneFourthFilled: ["ОформлениеКругЗаполненныйНаОднуЧетверть", pie(1)],
    AppearanceCircleRed: ["ОформлениеКругКрасный", dot(10, 10, 8, red)],
    AppearanceCircleThreeFourthFilled: ["ОформлениеКругЗаполненныйНаТриЧетверти", pie(3)],
    AppearanceCircleTwoFourthFilled: ["ОформлениеКругЗаполненныйНаДвеЧетверти", pie(2)],
    AppearanceCircleYellow: ["ОформлениеКругЖелтый", dot(10, 10, 8, yellow, gold)],
    AppearanceCross: ["ОформлениеКрест", cross()],
    AppearanceCrossIcon: ["ОформлениеЗнакКрест", round(cross(paper), "#ef6944")],
    AppearanceDashYellow: ["ОформлениеДефисЖелтый", box(2, 8, 16, 4, yellow, gold)],
    AppearanceDownArrowGray: ["ОформлениеСтрелкаВнизСерая", arrow(180, gray)],
    AppearanceDownArrowRed: ["ОформлениеСтрелкаВнизКрасная", arrow(180, red)],
    AppearanceDownInclineArrowGray: ["ОформлениеСтрелкаНаклоннаяВнизСерая", arrow(135, gray)],
    AppearanceDownInclineArrowRed: ["ОформлениеСтрелкаНаклоннаяВнизКрасная", arrow(135, red)],
    AppearanceDownInclineArrowYellow: ["ОформлениеСтрелкаНаклоннаяВнизЖелтая", arrow(135, gold)],
    AppearanceDownTriangleRed: ["ОформлениеТреугольникВнизКрасный", fill("M1 5h18l-9 11z", red)],
    AppearanceExclamationMark: ["ОформлениеВосклицательныйЗнак", label("!", gold, 19)],
    AppearanceExclamationMarkIcon: ["ОформлениеЗнакВосклицательныйЗнак", round(label("!", paper, 18), gold)],
    AppearanceFlagGreen: ["ОформлениеФлагЗеленый", flag(green)],
    AppearanceFlagRed: ["ОформлениеФлагКрасный", flag(red)],
    AppearanceFlagYellow: ["ОформлениеФлагЖелтый", flag(gold)],
    AppearanceRightArrowGray: ["ОформлениеСтрелкаВправоСерая", arrow(90, gray)],
    AppearanceRightArrowYellow: ["ОформлениеСтрелкаВправоЖелтая", arrow(90, gold)],
    AppearanceStarEmpty: ["ОформлениеЗвездаПустая", path(starPath, gray, paper)],
    AppearanceStarFilled: ["ОформлениеЗвездаЗаполненная", star],
    AppearanceStarHalfFilled: ["ОформлениеЗвездаЗаполненнаяНаполовину", path(starPath, gold, paper) + fill("M10 2L7.5 7.5 2 8l4 4-1 5 5-2.5z", gold)],
    AppearanceUpArrowGray: ["ОформлениеСтрелкаВверхСерая", arrow(0, gray)],
    AppearanceUpArrowGreen: ["ОформлениеСтрелкаВверхЗеленая", arrow(0, green)],
    AppearanceUpInclineArrowGray: ["ОформлениеСтрелкаНаклоннаяВверхСерая", arrow(45, gray)],
    AppearanceUpInclineArrowGreen: ["ОформлениеСтрелкаНаклоннаяВверхЗеленая", arrow(45, green)],
    AppearanceUpInclineArrowYellow: ["ОформлениеСтрелкаНаклоннаяВверхЖелтая", arrow(45, gold)],
    AppearanceUpTriangleGreen: ["ОформлениеТреугольникВверхЗеленый", fill("M1 15h18L10 4z", green)],
    Attach: ["Прикрепить", path("M14 8l-7 7a3 3 0 0 1-4-4l8-8a4 4 0 0 1 6 6l-8 8a5 5 0 0 1-7 0M6 12l7-7", blue)],
    Attribute: ["Реквизит", box(3, 8, 14, 4)],
    Back: ["Назад", badge(windowBox, arrow(-90))],
    BusinessProcess: ["БизнесПроцесс", branch],
    BusinessProcessObject: ["БизнесПроцессОбъект", branch],
    BusinessProcessStart: ["СтартБизнесПроцесса", path("M3 5v10M6 5v10", blue) + inset(play, 15, 5, 2.5)],
    CalculationRegister: ["РегистрРасчета", badge(grid, layers)],
    CalculationType: ["ВидРасчета", layers],
    Calculator: ["Калькулятор", calc],
    Calendar: ["Календарь", calendar],
    CancelSearch: ["ОтменитьПоиск", badge(lens, remove)],
    Catalog: ["Справочник", grid],
    CatalogObject: ["СправочникОбъект", grid],
    Change: ["Изменить", pencil],
    ChangeListItem: ["ИзменитьЭлементСписка", pencil],
    Char: ["Символ", label("Ω", ink, 17)],
    Chart: ["Диаграмма", bars],
    ChartOfAccounts: ["ПланСчетов", label("Tт")],
    ChartOfAccountsObject: ["ПланСчетовОбъект", label("T", blue, 18)],
    ChartOfCalculationTypes: ["ПланВидовРасчета", layers],
    ChartOfCalculationTypesObject: ["ПланВидовРасчетаОбъект", path("M2 10l8-5 8 5-8 5z", green, mint)],
    ChartOfCharacteristicTypes: ["ПланВидовХарактеристик", grid + path("M4 6h12", purple, "none", 2.5)],
    ChartOfCharacteristicTypesObject: ["ПланВидовХарактеристикОбъект", grid + path("M4 6h12", purple, "none", 2.5)],
    CheckAll: ["УстановитьФлажки", stack(check)],
    CheckSyntax: ["СинтаксическийКонтроль", badge(list, ok)],
    ChooseFromList: ["ВыбратьИзСписка", choice],
    ChooseTopLevel: ["ВыбратьВерхнийУровень", badge(tree, arrow(0))],
    ChooseType: ["ВыбратьТип", type],
    ChooseValue: ["ВыбратьЗначение", choice],
    Clear: ["Очистить", inset(cross(gray), 14, 3, 3)],
    ClearFilter: ["ОтключитьОтбор", badge(filter, remove)],
    CloneListItem: ["СкопироватьЭлементСписка", badge(file, add)],
    CloneObject: ["СкопироватьОбъект", badge(stack(file), round(plus, blue))],
    Close: ["Закрыть", cross(ink)],
    CollaborationSystemExternalUser: ["ВнешнийПользовательСистемыВзаимодействия", badge(person, arrow(45))],
    CollaborationSystemIntegrationUser: ["ПользовательИнтеграцииСистемыВзаимодействия", badge(globe, person)],
    CollaborationSystemUser: ["ПользовательСистемыВзаимодействия", path("M3 18q0-6 7-6t7 6") + dot(10, 6, 4, paper, ink)],
    CollapseAll: ["СвернутьВсе", inset(list, 14, 6, 3) + inset(arrow(0, gold), 12, -2, 4)],
    Constant: ["Константа", box(2, 10, 7, 7) + box(11, 10, 7, 7) + box(11, 1, 7, 7, mint)],
    Conversations: ["Обсуждения", stack(chat)],
    CreateFolder: ["СоздатьГруппу", badge(folder, add)],
    CreateInitialImage: ["СоздатьНачальныйОбраз", badge(db, arrow(135, green))],
    CreateListItem: ["СоздатьЭлементСписка", add],
    Credit: ["Кредит", label("Кт", red)],
    CustomExpression: ["ПроизвольноеВыражение", fx],
    CustomizeForm: ["ИзменитьФорму", badge(windowBox, gear)],
    CustomizeList: ["НастроитьСписок", badge(list, filter)],
    DataCompositionConditionalAppearance: ["УсловноеОформлениеКомпоновкиДанных", badge(grid, pencil)],
    DataCompositionConditionalAppearanceDisabled: ["УсловноеОформлениеКомпоновкиДанныхНедоступное", disabled(badge(grid, pencil))],
    DataCompositionDataParameters: ["ПараметрыДанныхКомпоновкиДанных", badge(grid, arrow(90))],
    DataCompositionFilter: ["ОтборКомпоновкиДанных", badge(grid, filter)],
    DataCompositionFilterDisabled: ["ОтборКомпоновкиДанныхНедоступный", disabled(badge(grid, filter))],
    DataCompositionGroupFields: ["ПоляГруппировкиКомпоновкиДанных", tableGroup],
    DataCompositionGroupFieldsDisabled: ["ПоляГруппировкиКомпоновкиДанныхНедоступные", disabled(tableGroup)],
    DataCompositionNewChart: ["НоваяДиаграммаКомпоновкиДанных", badge(bars, add)],
    DataCompositionNewGroup: ["НоваяГруппировкаКомпоновкиДанных", badge(branch, add)],
    DataCompositionNewNestedScheme: ["НоваяВложеннаяСхемаКомпоновкиДанных", badge(stack(file), add)],
    DataCompositionNewTable: ["НоваяТаблицаКомпоновкиДанных", badge(grid, add)],
    DataCompositionOrder: ["ПорядокКомпоновкиДанных", badge(grid, arrow(180))],
    DataCompositionOrderDisabled: ["ПорядокКомпоновкиДанныхНедоступный", disabled(badge(grid, arrow(180)))],
    DataCompositionOutputParameters: ["ПараметрыВыводаКомпоновкиДанных", settings],
    DataCompositionOutputParametersDisabled: ["ПараметрыВыводаКомпоновкиДанныхНедоступные", disabled(settings)],
    DataCompositionSelection: ["ВыборКомпоновкиДанных", badge(grid, list)],
    DataCompositionSelectionDisabled: ["ВыборКомпоновкиДанныхНедоступный", disabled(badge(grid, list))],
    DataCompositionSettingsWizard: ["КонструкторНастроекКомпоновкиДанных", badge(file, magic)],
    DataCompositionStandardSettings: ["СтандартнаяНастройкаКомпоновкиДанных", badge(file, undo)],
    DataCompositionUserFields: ["ПользовательскиеПоляКомпоновкиДанных", badge(grid, fx)],
    DataHistory: ["ИсторияДанных", badge(pencil, clock)],
    DataProcessor: ["Обработка", badge(cube, gear)],
    DataSearch: ["ПоискДанных", lens + dot(8, 8, 2, green)],
    Debit: ["Дебет", label("Дт", blue)],
    DebitCredit: ["ДебетКредит", inset(label("Дт", blue, 17), 13, 0, -1) + inset(label("Кт", red, 17), 13, 7, 8)],
    Delete: ["Удалить", remove],
    DeleteDirectly: ["УдалитьНепосредственно", round(cross(red), sky)],
    DeleteListItem: ["УдалитьЭлементСписка", remove],
    DeleteListItemDirectly: ["УдалитьЭлементСпискаНепосредственно", round(cross(red), sky)],
    Dendrogram: ["Дендрограмма", rotate(branch, 180)],
    DialogExclamation: ["ДиалогВосклицание", path("M10 2l9 16H1z", gold, yellow) + path("M10 8v4m0 3v.1", ink, "none", 2)],
    DialogInformation: ["ДиалогИнформация", info],
    DialogQuestion: ["ДиалогВопрос", question],
    DialogStop: ["ДиалогСтоп", dot(10, 10, 8, paper, red) + inset(cross(), 14, 3, 3)],
    Dimension: ["Измерение", path("M4 3v13h13M2 5l2-3 2 3m9 9 3 2-3 2") + dot(4, 16, 2.5, red)],
    Document: ["Документ", file],
    DocumentJournal: ["ЖурналДокументов", journal],
    DocumentObject: ["ДокументОбъект", file],
    DontDisturb: ["НеБеспокоить", badge(bell, remove)],
    DontNotify: ["НеОповещать", bell + slash],
    EditInDialog: ["РедактироватьВДиалоге", badge(windowBox, pencil)],
    EndEdit: ["ЗакончитьРедактирование", badge(pencil, ok)],
    Enum: ["Перечисление", label("{}", blue, 16)],
    EventLog: ["ЖурналРегистрации", badge(journal, clock)],
    EventLogByUser: ["ЖурналРегистрацииПоПользователю", badge(journal, person)],
    ExchangePlan: ["ПланОбмена", exchange],
    ExchangePlanObject: ["ПланОбменаОбъект", badge(db, link)],
    ExecuteTask: ["ВыполнитьЗадачу", task],
    ExpandAll: ["РазвернутьВсе", inset(list, 14, 6, 3) + inset(arrow(180, gold), 12, -2, 4)],
    ExternalDataSource: ["ВнешнийИсточникДанных", badge(db, cube)],
    ExternalDataSourceCube: ["ВнешнийИсточникДанныхКуб", cube],
    ExternalDataSourceCubeDimensionTable: ["ВнешнийИсточникДанныхКубТаблицаИзмерения", badge(cube, grid)],
    ExternalDataSourceFunction: ["ВнешнийИсточникДанныхФункция", badge(db, fx)],
    ExternalDataSourceTable: ["ВнешнийИсточникДанныхТаблица", badge(db, grid)],
    Favorites: ["Избранное", path(starPath, ink)],
    FilterAndSort: ["ОтборИСортировка", badge(filter, sortArrow(180))],
    FilterByCurrentValue: ["ОтборПоТекущемуЗначению", badge(filter, ok)],
    FilterByType: ["ОтборПоВиду", badge(filter, type)],
    FilterCriterion: ["КритерийОтбора", badge(filter, list)],
    FilterHistory: ["ИсторияОтборов", badge(filter, clock)],
    Find: ["Найти", lens],
    FindByNumber: ["НайтиПоНомеру", badge(lens, label("#", ink, 18))],
    FindInList: ["НайтиВСписке", badge(list, lens)],
    FindInTree: ["НайтиВДереве", badge(tree, lens)],
    FindNext: ["НайтиСледующий", badge(lens, arrow(90))],
    FindPrevious: ["НайтиПредыдущий", badge(lens, arrow(-90))],
    FixTable: ["ЗафиксироватьТаблицу", grid + path("M4 6h12M5 6v9", gold, "none", 2.5)],
    Form: ["Форма", windowBox + path("M5 10h7m-7 3h4", blue)],
    FormHelp: ["СправкаФормы", label("?", ink, 18)],
    FormattedString: ["ФорматированнаяСтрока", label("Ab", purple) + path("M3 17h14", red)],
    Forward: ["Вперед", badge(windowBox, arrow(90))],
    FunctionMenuCommand: ["КомандаМенюФункций", path("M3 5h14M3 10h14M3 15h14", ink, "none", 2.4)],
    GanttChart: ["ДиаграммаГанта", timeline],
    GenerateReport: ["СформироватьОтчет", play],
    GeographicalSchema: ["ГеографическаяСхема", globe],
    GetURL: ["ПолучитьНавигационнуюСсылку", link],
    GoBack: ["ПерейтиНазад", rotate(fill("M5 3l11 7-11 7z", blue), 180)],
    GoForward: ["ПерейтиВперед", fill("M5 3l11 7-11 7z", blue)],
    GoToBegin: ["ПерейтиКНачалу", fill("M15 3L5 10l10 7z", blue) + path("M3 3v14", blue)],
    GoToEnd: ["ПерейтиККонцу", fill("M5 3l10 7-10 7z", blue) + path("M17 3v14", blue)],
    GotoExternalURL: ["ПерейтиПоВнешнейНавигационнойСсылке", badge(globe, arrow(45, green))],
    GotoURL: ["ПерейтиПоНавигационнойСсылке", badge(link, arrow(90, green))],
    GraphicalSchema: ["ГрафическаяСхема", windowBox + inset(branch, 12, 4, 6)],
    GrayedAll: ["ЗатенитьФлажки", stack(box(2, 2, 16, 16, gray))],
    GroupConversation: ["ГрупповоеОбсуждение", stack(person)],
    Help: ["Справка", dot(10, 10, 8, paper, blue) + label("?", blue)],
    HidePassword: ["СкрытьПароль", eye + slash],
    HierarchicalView: ["ИерархическийПросмотр", tree],
    History: ["История", badge(clock, undo)],
    Information: ["Информация", dot(10, 10, 8, paper, blue) + label("i", blue)],
    InformationRegister: ["РегистрСведений", grid + path("M4 6h12", green, "none", 2)],
    InformationRegisterRecord: ["РегистрСведенийЗапись", box(2, 5, 16, 10) + path("M5 11l3-3 3 4 4-4", blue)],
    InputFieldCalculator: ["ПолеВводаКалькулятор", inset(calc, 16, 2, 2)],
    InputFieldCalendar: ["ПолеВводаКалендарь", inset(calendar, 16, 2, 2)],
    InputFieldChooseType: ["ПолеВводаВыбратьТип", type],
    InputFieldClear: ["ПолеВводаОчистить", inset(cross(gray), 14, 3, 3)],
    InputFieldOpen: ["ПолеВводаОткрыть", open],
    InputFieldSelect: ["ПолеВводаВыбрать", dots],
    InputOnBasis: ["ВводНаОсновании", badge(stack(file), arrow(135, green))],
    LevelDown: ["УровеньВниз", badge(folder, arrow(180))],
    LevelUp: ["УровеньВверх", badge(folder, arrow(0))],
    ListSettings: ["НастройкаСписка", badge(list, gear)],
    ListViewMode: ["РежимПросмотраСписка", tree],
    ListViewModeHierarchicalList: ["РежимПросмотраСпискаИерархическийСписок", badge(list, tree)],
    ListViewModeList: ["РежимПросмотраСпискаСписок", list],
    ListViewModeTree: ["РежимПросмотраСпискаДерево", badge(windowBox, tree)],
    LoadReportSettings: ["ЗагрузитьНастройкиОтчета", badge(gear, folder)],
    Magnifier: ["Лупа", open],
    MarkToDelete: ["ПометитьНаУдаление", badge(file, remove)],
    Message: ["Сообщение", chat],
    MessageHistory: ["ИсторияСообщений", badge(chat, clock)],
    MoveDown: ["ПереместитьВниз", arrow(180)],
    MoveItem: ["ПеренестиЭлемент", badge(tree, undo)],
    MoveLeft: ["ПереместитьВлево", arrow(-90)],
    MoveRight: ["ПереместитьВправо", arrow(90)],
    MoveUp: ["ПереместитьВверх", arrow(0)],
    NestedTable: ["ВложеннаяТаблица", stack(grid)],
    NewConversation: ["НовоеОбсуждение", badge(chat, add)],
    NewFolder: ["НоваяГруппа", badge(folder, add)],
    NewWindow: ["НовоеОкно", badge(windowBox, add)],
    Next: ["Следующий", badge(windowBox, arrow(180))],
    Notifications: ["Оповещения", bell],
    Notify: ["Оповещать", badge(bell, ok)],
    OpenFile: ["ОткрытьФайл", folder + path("M2 16l3-7h14l-3 7z", gold, paper)],
    OpenFromMainServer: ["ОткрытьСОсновногоСервера", cloud],
    OpenFromStandaloneServer: ["ОткрытьСАвтономногоСервера", cloud + slash],
    OutputList: ["ВывестиСписок", badge(list, printer)],
    Parameters: ["Параметры", path("M3 15l7-7a5 5 0 0 1 6-6l-3 4 2 2 3-2a5 5 0 0 1-6 6l-6 6z", ink, sky)],
    Picture: ["Картинка", box(2, 3, 16, 14, sky) + dot(13, 7, 2, gold) + fill("M3 16l5-7 4 5 2-2 3 4z", green)],
    PivotChart: ["СводнаяДиаграмма", badge(bars, grid)],
    Post: ["Провести", badge(file, arrow(135, green))],
    Previous: ["Предыдущий", badge(windowBox, arrow(0))],
    Print: ["Печать", printer],
    PrintImmediately: ["ПечатьСразу", badge(printer, ok)],
    Properties: ["Свойства", badge(file, gear)],
    QueryWizard: ["КонструкторЗапроса", query],
    QueryWizardCreateNestedQuery: ["КонструкторЗапросаСоздатьВложенныйЗапрос", badge(stack(grid), add)],
    QueryWizardCreateTempTableDescription: ["КонструкторЗапросаСоздатьОписаниеВременнойТаблицы", badge(temp, add)],
    QueryWizardCreateTempTableDropQuery: ["КонструкторЗапросаСоздатьЗапросУничтоженияВременнойТаблицы", badge(temp, remove)],
    QueryWizardNestedQuery: ["КонструкторЗапросаВложенныйЗапрос", badge(stack(grid), lens)],
    QueryWizardReplaceTable: ["КонструкторЗапросаЗаменитьТаблицу", badge(grid, refresh)],
    QueryWizardShowChangesTables: ["КонструкторЗапросаОтображатьТаблицыИзменений", badge(stack(grid), pencil)],
    QueryWizardTableParameters: ["КонструкторЗапросаПараметрыТаблицы", badge(temp, gear)],
    QueryWizardTempTable: ["КонструкторЗапросаВременнаяТаблица", temp],
    QueryWizardTempTableDescription: ["КонструкторЗапросаОписаниеВременнойТаблицы", badge(temp, file)],
    QueryWizardTempTablesGroup: ["КонструкторЗапросаГруппаВременныхТаблиц", badge(temp, folder)],
    ReadChanges: ["ПрочитатьИзменения", badge(db, envelope)],
    Refresh: ["Обновить", refresh],
    Rename: ["Переименовать", box(2, 6, 16, 8, paper) + path("M8 2h4M10 2v16m-2 0h4", blue)],
    Replace: ["Заменить", badge(lens, refresh)],
    Report: ["Отчет", report],
    ReportSettings: ["НастройкиОтчета", reportOptions],
    Reread: ["Перечитать", badge(file, refresh)],
    Resource: ["Ресурс", path("M4 7l7-5 5 3v9l-7 4-5-3z", green, mint) + path("M4 7l5 3 7-5M9 10v8", green)],
    RestoreValues: ["ВосстановитьЗначения", badge(file, arrow(0, green))],
    RotateClockwise: ["ПовернутьПоЧасовойСтрелке", turn],
    RotateCounterclockwise: ["ПовернутьПротивЧасовойСтрелки", '<g transform="translate(20 0) scale(-1 1)">' + turn + '</g>'],
    SaveFile: ["СохранитьФайл", disk],
    SaveReportSettings: ["СохранитьНастройкиОтчета", badge(disk, gear)],
    SaveValues: ["СохранитьЗначения", badge(file, arrow(180, green))],
    ScheduledJob: ["РегламентноеЗадание", badge(clock, gear)],
    ScheduledJobs: ["РегламентныеЗадания", stack(clock)],
    SearchControl: ["УправлениеПоиском", lens],
    Select: ["Выбрать", dots],
    SendMessage: ["ОтправитьСообщение", path("M2 8l16-6-6 16-3-7z", blue, sky) + path("M9 11l8-8", blue)],
    SetDateInterval: ["УстановитьИнтервал", calendar + path("M4 13h12M6 11l-2 2 2 2m8-4 2 2-2 2", purple)],
    SetListItemDeletionMark: ["УстановитьПометкуУдаленияЭлементаСписка", badge(file, remove)],
    SetTime: ["УстановитьВремя", clock],
    Setting: ["Настройка", gear],
    SettingsStorage: ["ХранилищеНастроек", badge(db, gear)],
    ShowData: ["ПоказатьДанные", badge(lens, grid)],
    ShowInList: ["ПоказатьВСписке", badge(list, arrow(90, green))],
    ShowPassword: ["ПоказатьПароль", eye],
    Sort: ["Сортировка", badge(list, refresh)],
    SortList: ["СортироватьСписок", sortArrow(180)],
    SortListAsc: ["СортироватьСписокПоВозрастанию", inset(label("А", blue, 19), 10, 0, 0) + inset(label("Я", red, 19), 10, 0, 10) + inset(arrow(180), 14, 7, 3)],
    SortListDesc: ["СортироватьСписокПоУбыванию", inset(label("Я", red, 19), 10, 0, 0) + inset(label("А", blue, 19), 10, 0, 10) + inset(arrow(180), 14, 7, 3)],
    SortedAsc: ["ОтсортированоПоВозрастанию", path("M10 2v16M6 14l4 4 4-4", blue, "none", 2)],
    SortedDesc: ["ОтсортированоПоУбыванию", path("M10 18V2M6 6l4-4 4 4", blue, "none", 2)],
    SpreadsheetDeleteComment: ["ТабличныйДокументУдалитьПримечание", badge(note, remove)],
    SpreadsheetDeletePageBreak: ["ТабличныйДокументУдалитьРазрывСтраницы", badge(lineBreak, remove)],
    SpreadsheetInsertComment: ["ТабличныйДокументВставитьПримечание", badge(note, add)],
    SpreadsheetInsertPageBreak: ["ТабличныйДокументВставитьРазрывСтраницы", badge(lineBreak, add)],
    SpreadsheetReadOnly: ["ТабличныйДокументТолькоПросмотр", badge(grid, padlock)],
    SpreadsheetShowComments: ["ТабличныйДокументОтображатьПримечания", note],
    SpreadsheetShowGrid: ["ТабличныйДокументОтображатьСетку", grid + path("M7 3v5m5-5v5", blue, "none", 1.4)],
    SpreadsheetShowGroups: ["ТабличныйДокументОтображатьГруппировки", badge(grid, tree)],
    SpreadsheetShowHeaders: ["ТабличныйДокументОтображатьЗаголовки", grid + path("M4 6h12M5 6v9", blue, "none", 2)],
    StartVideoconference: ["НачатьВидеоконференцию", box(2, 5, 11, 10, mint) + path("M13 8l5-3v10l-5-3z", green, mint)],
    Stop: ["Остановить", box(3, 3, 14, 14, red, red, 3) + inset(cross(paper), 13, 3.5, 3.5)],
    SwitchActivity: ["ПереключитьАктивность", fill("M1 5h11l-5 10H1z", blue) + fill("M14 5h5v10H9z", gray)],
    SyncContents: ["НайтиВСодержании", badge(journal, lens)],
    Task: ["Задача", badge(list, tick())],
    TaskObject: ["ЗадачаОбъект", badge(list, tick())],
    Today: ["Сегодня", calendarDay],
    UncheckAll: ["СнятьФлажки", stack(box(2, 2, 16, 16, paper))],
    UndoPosting: ["ОтменаПроведения", badge(file, rotate(arrow(0, red), -45))],
    User: ["Пользователь", person],
    UserWithAuthentication: ["ПользовательСАутентификацией", badge(person, padlock)],
    UserWithoutNecessaryProperties: ["ПользовательБезНеобходимыхСвойств", badge(person, question)],
    ViewByOwner: ["ПросмотрПоВладельцу", badge(tree, person)],
    Write: ["Записать", disk],
    WriteAndClose: ["ЗаписатьИЗакрыть", badge(disk, ok)],
    WriteChanges: ["ЗаписатьИзменения", badge(envelope, arrow(135, green))],
    Zoom: ["ИзменитьМасштаб", badge(lens, add)],
    ZoomIn: ["УвеличитьМасштаб", lens + path("M5 8h6M8 5v6", ink)],
    ZoomOut: ["УменьшитьМасштаб", lens + path("M5 8h6", ink)],
  };
  const names = Object.keys(entries).sort((a, b) => a.localeCompare(b, "en"));
  const byName = new Map();
  const urls = new Map();
  for (const key of names) {
    byName.set(key.toLowerCase(), key);
    byName.set(entries[key][0].toLowerCase(), key);
  }
  // Compatibility with links offered by older BetterTools versions.
  byName.set("add", "AddListItem");
  // Some Syntax Assistant versions also spell the Cyrillic с with a Latin c.
  for (const key of ["AppearanceExclamationMark", "AppearanceExclamationMarkIcon"])
    byName.set(entries[key][0].toLowerCase().replace("вос", "воc"), key);
  function resolve(ref) {
    const name = /^(?:StdPicture|БиблиотекаКартинок)\.(.+)$/i.exec(ref?.ref || ref)?.[1];
    return name && byName.get(name.toLowerCase());
  }
  function svg(key) {
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" width="20" height="20" aria-hidden="true" stroke-linejoin="round" stroke-linecap="round">${entries[key][1]}</svg>`;
  }
  function url(ref) {
    const key = resolve(ref);
    if (!key) return "";
    if (!urls.has(key)) urls.set(key, "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg(key)));
    return urls.get(key);
  }
  return { names, resolve, svg, url, russian: key => entries[key][0] };
})();

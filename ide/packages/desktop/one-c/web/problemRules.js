// The Problems view groups known rule codes independently of LSP severity.
// Types are the IDE's mapping of rule type, tags and subject to the filter vocabulary.
window.problemRules = (() => {
  const levels = {
    BLOCKER: [tr("Блокирующая"), tr("Блокирующие"), "ban"],
    CRITICAL: [tr("Критическая"), tr("Критические"), "arrow-up"],
    MAJOR: [tr("Значительная"), tr("Значительные"), "chevrons-up"],
    MINOR: [tr("Незначительная"), tr("Незначительные"), "chevrons-down"],
    INFO: [tr("Тривиальная"), tr("Тривиальные"), "arrow-down"],
  };
  const types = {
    warning: [tr("Предупреждение"), "triangle-alert"],
    security: [tr("Безопасность"), "lock"],
    performance: [tr("Производительность"), "chart-no-axes-combined"],
    portability: [tr("Переносимость"), "globe"],
    library: [tr("Разработка и использование библиотек"), "book-open"],
    coding: [tr("Стандарты кодирования"), "file-code"],
    interface: [tr("Стандарты разработки интерфейсов"), "panels-top-left"],
    spelling: [tr("Орфография"), "spell-check"],
    integrity: [tr("Критическая проблема целостности данных"), "database"],
  };
  const rules = new Map();
  function add(level, type, codes) {
    for (const code of codes.trim().split(/\s+/)) rules.set(code, { level, type });
  }
  add(
    "BLOCKER",
    "coding",
    `
    ForbiddenMetadataName`,
  );
  add(
    "BLOCKER",
    "interface",
    `
    ServerSideExportFormMethod`,
  );
  add(
    "BLOCKER",
    "library",
    `
    CommonModuleAssign MissingCommonModuleMethod`,
  );
  add(
    "BLOCKER",
    "warning",
    `
    CodeBlockBeforeSub GlobalContextMethodCollision8312 IncorrectUseOfStrTemplate
    MissingEventSubscriptionHandler ProcedureReturnsValue QueryToMissingMetadata ThisObjectAssign
    UnaryPlusInConcatenation UnionFieldCountMismatch UnknownPredefinedValueInQuery
    UnsafeSafeModeMethodCall WrongUseFunctionProceedWithCall`,
  );
  add(
    "CRITICAL",
    "coding",
    `
    SameMetadataObjectAndChildNames TimeoutsInExternalResources UnknownPreprocessorSymbol UsingGoto
    UsingHardcodePath`,
  );
  add(
    "CRITICAL",
    "integrity",
    `
    DataExchangeLoading WrongUseOfRollbackTransactionMethod`,
  );
  add(
    "CRITICAL",
    "interface",
    `
    WrongDataPathForFormElements`,
  );
  add(
    "CRITICAL",
    "library",
    `
    CommonModuleVariables`,
  );
  add(
    "CRITICAL",
    "performance",
    `
    CreateQueryInCycle MissingTempStorageDeletion`,
  );
  add(
    "CRITICAL",
    "portability",
    `
    UsingObjectNotAvailableUnix`,
  );
  add(
    "CRITICAL",
    "security",
    `
    ExecuteExternalCode ExecuteExternalCodeInCommonModule OSUsersMethod SetPermissionsForNewObjects
    UseSystemInformation UsingExternalCodeTools UsingHardcodeNetworkAddress
    UsingHardcodeSecretInformation`,
  );
  add(
    "CRITICAL",
    "warning",
    `
    CognitiveComplexity CyclomaticComplexity FieldsFromJoinsWithoutIsNull MultilineStringInQuery
    NestedStatements ParseError ScheduledJobHandler ServerCallsInFormEvents SeveralCompilerDirectives
    UnresolvedBareCall UnresolvedName UseLessForEach WrongHttpServiceHandler WrongWebServiceHandler`,
  );
  // Our own rules, see module_rules.py.
  add("CRITICAL", "warning", "AwaitOutsideAsync QueryParameterNotSet BuiltinMethodConflict FormDataObjectMethod");
  add(
    "INFO",
    "coding",
    `
    CanonicalSpellingKeywords CodeOutOfRegion CommandModuleExportMethods DuplicateRegion EmptyRegion
    EventHandlerOutsideEventRegion FunctionNameStartsWithGet IncorrectLineBreak NonStandardRegion
    RedundantAccessToObject SpaceAtStartComment UsageWriteLogEvent MissingSpace`,
  );
  add(
    "INFO",
    "interface",
    `
    DeprecatedTypeManagedForm FormDataToValue`,
  );
  add(
    "INFO",
    "library",
    `
    CommonModuleNameWords PublicMethodsDescription`,
  );
  add(
    "INFO",
    "spelling",
    `
    Typo YoLetterUsage`,
  );
  add(
    "INFO",
    "warning",
    `
    BadExceptionCategory ConsecutiveEmptyLines DeprecatedAttributes8312 EmptyStatement
    UselessTernaryOperator UsingServiceTag`,
  );
  add(
    "MAJOR",
    "coding",
    `
    AssignAliasFieldsInQuery CompilationDirectiveLost CompilationDirectiveNeedLess
    DeprecatedCurrentDate EventHandlerInvalidSignature ExtraCommas IncorrectUseLikeInQuery
    InvalidCharacterInFile MetadataObjectNameLength MissingCodeTryCatchEx MissingParameterDescription
    MissingReturnedValueDescription MissingTemporaryFileDeletion OrderOfParams OrdinaryAppSupport
    QueryParseError ReservedParameterNames SelectTopWithoutOrderBy TempFilesDir TryNumber
    UnusedLocalMethod UsingCancelParameter UsingSynchronousCalls`,
  );
  add(
    "MAJOR",
    "integrity",
    `
    BeginTransactionBeforeTryCatch CommitTransactionOutsideTryCatch DeletingCollectionItem
    DenyIncompleteValues DuplicatedInsertionIntoCollection PairingBrokenTransaction UnsafeFindByCode`,
  );
  add(
    "MAJOR",
    "interface",
    `
    GetFormMethod UsingModalWindows`,
  );
  add(
    "MAJOR",
    "library",
    `
    CachedPublic CommonModuleInvalidType CommonModuleNameCached CommonModuleNameClientServer
    CommonModuleNameFullAccess CommonModuleNameGlobalClient CommonModuleNameGlobal ExportVariables
    NonExportMethodsInApiRegion`,
  );
  add(
    "MAJOR",
    "performance",
    `
    FullOuterJoinQuery JoinWithSubQuery JoinWithVirtualTable LogicalOrInJoinQuerySection
    LogicalOrInTheWhereSectionOfQuery QueryNestedFieldsByDot RefOveruse SelfInsertion
    TransferringParametersBetweenClientAndServer UsingFindElementByString
    VirtualTableCallWithoutParameters`,
  );
  add(
    "MAJOR",
    "security",
    `
    DisableSafeMode ExternalAppStarting FileSystemAccess InternetAccess PrivilegedModuleMethodCall
    SetPrivilegedMode`,
  );
  add(
    "MAJOR",
    "spelling",
    `
    BadWords`,
  );
  add(
    "MAJOR",
    "warning",
    `
    AllFunctionPathMustHaveReturn AssignToReadOnlyProperty CodeAfterAsyncCall CrazyMultilineString
    DoubleNegatives EmptyCodeBlock FunctionOutParameter FunctionReturnsSamePrimitive
    FunctionShouldHaveReturn IdenticalExpressions IfElseDuplicatedCondition IfElseIfEndsWithElse
    IsInRoleMethod MethodSize MissedRequiredParameter MultilingualStringUsingWithTemplate
    NestedTernaryOperator ProtectedModule RewriteMethodParameter SelfAssign UnavailableMemberCall
    UnknownMember UnusedLocalVariable UnusedParameters UsingLikeInQuery`,
  );
  add(
    "MINOR",
    "coding",
    `
    CommentedCode ExcessiveAutoTestCheck LineLength MissingVariablesDescription
    NestedFunctionInParameters NumberOfOptionalParams NumberOfParams
    NumberOfValuesInStructureConstructor OneStatementPerLine SemicolonPresence`,
  );
  add(
    "MINOR",
    "interface",
    `
    DeprecatedMessage StyleElementConstructors UsingThisForm`,
  );
  add(
    "MINOR",
    "library",
    `
    CommonModuleMissingAPI CommonModuleNameClient CommonModuleNameServerCall`,
  );
  add(
    "MINOR",
    "performance",
    `
    UnionAll`,
  );
  add(
    "MINOR",
    "spelling",
    `
    LatinAndCyrillicSymbolInWord`,
  );
  add(
    "MINOR",
    "warning",
    `
    CompareWithBoolean DeprecatedFind DeprecatedMethodCall DuplicateStringLiteral
    IfConditionComplexity IfElseDuplicatedCodeBlock MagicDate MagicNumber
    MultilingualStringHasAllDeclaredLanguages NestedConstructorsInStructureDeclaration
    TernaryOperatorUsage TooManyReturns UnreachableCode`,
  );

  function classify(code, severity) {
    return (
      rules.get(code) || {
        level: ["", "CRITICAL", "MAJOR", "MINOR", "INFO"][severity],
        type: "warning",
      }
    );
  }
  return { levels, types, classify };
})();

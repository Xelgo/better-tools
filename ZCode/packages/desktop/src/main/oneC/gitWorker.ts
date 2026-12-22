import { createGitService } from "@zcode/services/node";

type Request = { op: string; path: string; branch: string; message: string; staged: boolean };

async function execute({ op, path, branch, message, staged }: Request) {
  const git = createGitService({ statusOutputBytes: 64 * 1024 * 1024 });
  const workspacePath = process.cwd();
  const request = { workspacePath };
  switch (op) {
    case "status": {
      const { summary, stagedChanges, unstagedChanges } = await git.refresh(request);
      if (!summary.isGitAvailable || !summary.isRepository)
        throw Error("Не найден репозиторий Git в папке проекта.");
      const { branches } = await git.getLocalBranches(request);
      const { commits } =
        branches.length || summary.headRefType === "detached"
          ? await git.getCommitGraph({ workspacePath, maxCount: 100 })
          : { commits: [] };
      const files = (changes: typeof stagedChanges) =>
        changes.map(({ workspaceRelativePath, x, y, isStaged, isConflicted, isUntracked, added, removed }) => ({
          workspaceRelativePath, x, y, isStaged, isConflicted, isUntracked, added, removed,
        }));
      return {
        summary,
        stagedChanges: files(stagedChanges),
        unstagedChanges: files(unstagedChanges),
        branches,
        commits,
      };
    }
    case "fileDiff": {
      const diff = await git.getDiff({ workspacePath, path, staged });
      return { text: diff.patch || diff.summary || "Нет различий" };
    }
    case "stage":
      return git.stagePaths({ workspacePath, paths: [path] });
    case "unstage":
      return git.unstagePaths({ workspacePath, paths: [path] });
    case "commit":
      return git.commit({ workspacePath, message, stagedOnly: true });
    case "push":
      return git.push(request);
    case "switch":
    case "create": {
      const result =
        op === "switch"
          ? await git.switchBranch({ workspacePath, targetBranchName: branch })
          : await git.createBranchAndSwitch({ workspacePath, branchName: branch });
      if (!result.ok) throw Error(result.issues.map((issue) => issue.message).join("\n"));
      return {};
    }
    default:
      throw Error("Неизвестная команда Git");
  }
}

let input = "";
process.stdin.setEncoding("utf8");
for await (const chunk of process.stdin) input += chunk;
try {
  const data = await execute(JSON.parse(input));
  process.stdout.write(JSON.stringify(data ?? {}));
} catch (error) {
  process.stdout.write(
    JSON.stringify({ error: error instanceof Error ? error.message : "Ошибка Git" }),
  );
}

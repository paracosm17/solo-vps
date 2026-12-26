const shellCommands = new Set([
  "age", "ansible", "ansible-playbook", "apt", "apt-get", "awk", "cat",
  "cd", "chmod", "chown", "cp", "curl", "dig", "docker", "docker-compose",
  "echo", "export", "find", "gh", "git", "grep", "gzip", "host", "jq",
  "journalctl", "make", "mkdir", "mv", "nslookup", "openssl", "pg_dump",
  "pg_restore", "pip", "pip3", "printf", "psql", "python", "python3", "read",
  "restic", "rm", "rsync", "scp", "sed", "set", "sleep", "sops", "source",
  "ssh", "ssh-keygen", "sudo", "systemctl", "tar", "tee", "test", "ufw",
  "unzip", "wget", "yq", "zsh"
]);

const shellSelector = [
  ".highlight.language-bash code",
  ".highlight.language-sh code",
  ".highlight.language-shell code",
  ".highlight.language-zsh code",
  "code.language-bash",
  "code.language-sh",
  "code.language-shell",
  "code.language-zsh"
].join(",");

const enhanceShellTextNode = (node) => {
  const parent = node.parentElement;
  if (!parent || !node.nodeValue || !node.nodeValue.trim()) return;

  // Preserve tokens that Pygments already classified. Plain Text tokens are
  // left as bare text (or inside line-id spans without a class), which is the
  // part we enrich here.
  if (parent.matches("span[class]")) return;

  const parts = node.nodeValue.split(/(\s+|&&|\|\||[;|])/g);
  let changed = false;
  const fragment = document.createDocumentFragment();

  for (const part of parts) {
    if (!part) continue;
    const bare = part.replace(/^[('"`]+|[)'"`,]+$/g, "");
    let className = "";

    if (shellCommands.has(bare)) {
      className = "solo-shell-command";
    } else if (/^--?[A-Za-z0-9][A-Za-z0-9_-]*$/.test(bare)) {
      className = "solo-shell-option";
    }

    if (!className) {
      fragment.appendChild(document.createTextNode(part));
      continue;
    }

    changed = true;
    const start = part.indexOf(bare);
    if (start > 0) fragment.appendChild(document.createTextNode(part.slice(0, start)));
    const span = document.createElement("span");
    span.className = className;
    span.textContent = bare;
    fragment.appendChild(span);
    const end = start + bare.length;
    if (end < part.length) fragment.appendChild(document.createTextNode(part.slice(end)));
  }

  if (changed) node.replaceWith(fragment);
};

export const enhanceShellBlocks = () => {
  document.querySelectorAll(shellSelector).forEach((code) => {
    if (code.dataset.soloShellEnhanced === "true") return;
    const walker = document.createTreeWalker(code, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach(enhanceShellTextNode);
    code.dataset.soloShellEnhanced = "true";
  });
};

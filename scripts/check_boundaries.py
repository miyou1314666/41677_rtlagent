"""Check repository imports and package cycles without extra dependencies."""

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("agent", "adapter", "scripts", "serve", "tests")
PRODUCTION = ("agent", "adapter", "serve")


def boundary_error(module, dependency):
    """Return a violation for the maintained architecture packages, if any."""
    rules = (
        ("agent.solver.", ("agent.solver", "agent.context", "agent.run",
                           "agent.models.base", "agent.verification")),
        ("agent.context.", ("agent.context", "agent.run.context_metrics")),
        ("agent.models.", ("agent.models",)),
        ("agent.verification.", ("agent.verification", "agent.models.base",
                                 "agent.tools", "agent.run")),
        ("agent.tools.", ("agent.tools",)),
        ("agent.run.", ("agent.run",)),
        ("adapter.windows.", ("adapter.windows", "agent.tools")),
        ("serve.", ("serve", "agent.bootstrap", "agent.config",
                    "agent.solver", "agent.run", "agent.models")),
    )
    for prefix, allowed in rules:
        # Initializers own the same boundary as the modules below them.
        if module == prefix.rstrip(".") or module.startswith(prefix):
            if dependency.split(".")[0] not in PACKAGES:
                return None
            if prefix == "agent.solver." and dependency.startswith("agent.models.") \
                    and not (dependency == "agent.models.base" or
                             dependency.startswith("agent.models.base.")):
                return f"{module} imports a concrete model: {dependency}"
            if not any(dependency == item or dependency.startswith(item + ".") for item in allowed):
                return f"{module} imports outside its boundary: {dependency}"
            return None
    return None


def module_name(path, root):
    parts = path.relative_to(root).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path, module, is_package=False):
    names = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module.split(".") if is_package else module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                raise ValueError(f"{path}: wildcard import")
            if node.level:
                if node.level > len(package):
                    raise ValueError(f"{path}: relative import escapes its package")
                base_parts = package[:len(package) - node.level + 1]
                base = ".".join([*base_parts, *(node.module or "").split(".")]).strip(".")
            else:
                base = node.module or ""
            names.add(base)
            names.update(base + "." + alias.name for alias in node.names)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "__import__":
            raise ValueError(f"{path}: dynamic import")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and isinstance(node.func.value, ast.Attribute) \
                and isinstance(node.func.value.value, ast.Name) \
                and node.func.value.value.id == "sys" and node.func.value.attr == "path" \
                and node.func.attr in ("insert", "append", "extend"):
            raise ValueError(f"{path}: sys.path mutation")
    return names


def scan(root=ROOT):
    """Return (module count, violations) for the real tree or a test fixture."""
    root = Path(root)
    modules = {}
    for package in PACKAGES:
        for path in (root / package).rglob("*.py"):
            modules[module_name(path, root)] = path
    graph = {name: set() for name in modules}
    errors = []
    for name, path in sorted(modules.items()):
        try:
            dependencies = imports(path, name, path.name == "__init__.py")
        except (SyntaxError, ValueError) as exc:
            errors.append(str(exc))
            continue
        owner = name.split(".")[0]
        for dependency in dependencies:
            target = dependency.split(".")[0]
            if target not in PACKAGES:
                continue
            if owner in PRODUCTION and target in ("scripts", "tests"):
                errors.append(f"{name} imports developer/test code: {dependency}")
            if owner == "scripts" and target == "tests":
                errors.append(f"{name} imports test code: {dependency}")
            violation = boundary_error(name, dependency)
            if violation:
                errors.append(violation)
            # Explicit cross-package imports must not reach underscored symbols.
            if dependency.rsplit(".", 1)[-1].startswith("_") and target in PACKAGES \
                    and name.split(".")[:2] != dependency.split(".")[:2]:
                errors.append(f"{name} imports a private symbol: {dependency}")
            if name == "agent.tools.execution.base" and target in PACKAGES:
                errors.append(f"execution base imports implementation: {dependency}")
            # Importing a child module also executes every parent package initializer.
            parts = dependency.split(".")
            for length in range(1, len(parts) + 1):
                resolved = ".".join(parts[:length])
                if resolved in modules and resolved != name:
                    graph[name].add(resolved)

    active = set()
    done = set()
    def visit(module, route):
        if module in active:
            errors.append("import cycle: " + " -> ".join([*route, module]))
            return
        if module in done:
            return
        active.add(module)
        for dependency in sorted(graph[module]):
            visit(dependency, [*route, module])
        active.remove(module)
        done.add(module)
    for module in sorted(modules):
        visit(module, [])
    return len(modules), errors


def main():
    count, errors = scan()
    for error in errors:
        print(error)
    print(f"Checked {count} modules; {len(errors)} boundary/cycle errors")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

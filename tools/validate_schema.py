#!/usr/bin/env python3
import sys
import argparse
from pathlib import Path
from jsonschema import Draft7Validator, Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012, DRAFT7

if __package__:
    from .pipeline_nodes import definition_lines, json_files, read_json
else:
    from pipeline_nodes import definition_lines, json_files, read_json


def get_validator_class(schema):
    """根据 schema 的 $schema 字段选择合适的验证器"""
    schema_uri = schema.get("$schema", "")

    if "draft-07" in schema_uri or "draft/07" in schema_uri:
        return Draft7Validator
    elif "2020-12" in schema_uri:
        return Draft202012Validator
    else:
        # 默认使用 2020-12
        return Draft202012Validator


def validate_file(file_path, validator):
    """验证单个文件"""
    try:
        data = read_json(file_path, strict=True)
        errors = list(validator.iter_errors(data))

        if errors:
            print(f"\n❌ Validation failed for {file_path}:")
            print(f"   Found {len(errors)} error(s):")
            lines = definition_lines(file_path)
            for error in errors[:10]:
                path = "/" + "/".join(str(p) for p in error.path)
                line_num = lines.get(error.path[0]) if error.path else None
                if line_num:
                    print(
                        f"::error file={file_path},line={line_num},title=Schema Validation Error::{path}: {error.message}"
                    )
                else:
                    print(
                        f"::error file={file_path},title=Schema Validation Error::{path}: {error.message}"
                    )
            return False

        print(f"✓ {file_path}")
        return True
    except Exception as e:
        print(f"\n❌ Error validating {file_path}: {e}")
        # 输出GitHub Actions格式的错误注解
        print(f"::error file={file_path},title=Validation Error::{e}")
        return False


def create_validator(schema, schema_store):
    """按 Schema 版本从本地注册表解析引用。"""
    validator_class = get_validator_class(schema)
    spec = DRAFT202012 if validator_class is Draft202012Validator else DRAFT7
    resources = (
        (uri, Resource.from_contents(content, default_specification=spec))
        for uri, content in schema_store.items()
    )
    return validator_class(schema, registry=Registry().with_resources(resources))


def main():
    parser = argparse.ArgumentParser(
        description="Validate JSON/JSONC files against JSON Schema"
    )
    parser.add_argument(
        "--schema-dir",
        type=str,
        default="tools/schema",
        help="Directory containing schema files (default: tools/schema)",
    )
    parser.add_argument(
        "--resource-dirs",
        type=str,
        nargs="+",
        default=["assets/resource"],
        help="Directories containing resource files to validate (default: assets/resource; "
        "assets/resource covers every bundle under it, e.g. assets/resource/base)",
    )
    parser.add_argument(
        "--exclude-dirs",
        type=str,
        nargs="*",
        default=[],
        help="Directories to exclude from pipeline validation (default: none)",
    )
    parser.add_argument(
        "--interface-files",
        type=str,
        nargs="+",
        default=["assets/interface.json"],
        help="Path to interface.json files (default: assets/interface.json)",
    )
    parser.add_argument(
        "--task-dirs",
        type=str,
        nargs="*",
        default=[],
        help="Directories containing task files to validate against interface_import.schema.json (default: none)",
    )

    args = parser.parse_args()

    all_valid = True

    # 加载所有 schema 文件
    schema_dir = Path(args.schema_dir).resolve()
    schema_store = {}

    print("Loading schemas...")
    for schema_file in schema_dir.glob("*.json"):
        try:
            schema = read_json(schema_file, strict=True)
            # 使用多种格式的 URI 作为 key
            file_uri = schema_file.as_uri()
            relative_path = f"./{schema_file.name}"
            absolute_path = f"/{schema_file.name}"

            schema_store[file_uri] = schema
            schema_store[relative_path] = schema
            schema_store[absolute_path] = schema
        except Exception as e:
            print(f"Warning: Failed to load schema {schema_file}: {e}")

    # 加载并创建 pipeline validator
    pipeline_schema_path = schema_dir / "pipeline.schema.json"
    pipeline_schema = read_json(pipeline_schema_path, strict=True)
    pipeline_schema_uri = pipeline_schema_path.as_uri()
    schema_store[pipeline_schema_uri] = pipeline_schema

    pipeline_validator = create_validator(pipeline_schema, schema_store)

    # 准备排除目录列表
    exclude_paths = [Path(d).resolve() for d in args.exclude_dirs]

    def is_excluded(file_path):
        """检查文件是否在排除目录中"""
        file_path = Path(file_path).resolve()
        for exclude_path in exclude_paths:
            try:
                file_path.relative_to(exclude_path)
                return True
            except ValueError:
                continue
        return False

    print("Validating pipeline resources...")
    # 验证 pipeline 资源文件
    for resource_dir in args.resource_dirs:
        resource_path = Path(resource_dir)
        if not resource_path.exists():
            print(
                f"Warning: Resource directory {resource_dir} does not exist, skipping..."
            )
            continue

        for file_path in json_files(resource_path):
            if not is_excluded(file_path) and not validate_file(file_path, pipeline_validator):
                all_valid = False

    print("\nValidating interface files...")
    # 验证 interface 文件
    interface_schema_path = schema_dir / "interface.schema.json"
    if interface_schema_path.exists():
        interface_schema = read_json(interface_schema_path, strict=True)
        interface_schema_uri = interface_schema_path.as_uri()
        schema_store[interface_schema_uri] = interface_schema

        interface_validator = create_validator(interface_schema, schema_store)

        for interface_file in args.interface_files:
            interface_path = Path(interface_file)
            if interface_path.exists():
                if not validate_file(interface_path, interface_validator):
                    all_valid = False
            else:
                print(
                    f"Warning: Interface file {interface_file} does not exist, skipping..."
                )

    # 验证 task 文件
    if args.task_dirs:
        print("\nValidating task files...")
        task_schema_path = schema_dir / "interface_import.schema.json"
        if task_schema_path.exists():
            task_schema = read_json(task_schema_path, strict=True)
            task_schema_uri = task_schema_path.as_uri()
            schema_store[task_schema_uri] = task_schema

            task_validator = create_validator(task_schema, schema_store)

            for task_dir in args.task_dirs:
                task_path = Path(task_dir)
                if not task_path.exists():
                    print(
                        f"Warning: Task directory {task_dir} does not exist, skipping..."
                    )
                    continue

                for file_path in json_files(task_path):
                    if not validate_file(file_path, task_validator):
                        all_valid = False
        else:
            print(
                f"Warning: Task schema {task_schema_path} does not exist, skipping task validation..."
            )

    if all_valid:
        print("\n✅ All validations passed!")
        sys.exit(0)
    else:
        print("\n❌ Some validations failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()

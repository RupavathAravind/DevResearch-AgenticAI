from app.services.code_parser import CodeParser


source_code = """
class UserService:

    def get_user(self, user_id):
        return user_id

    def delete_user(self, user_id):
        return True


def create_user(name):
    return name
"""


parser = CodeParser()

nodes = parser.parse(
    source_code,
    "python",
)

print(f"Found {len(nodes)} semantic nodes")

for node in nodes:
    print()
    print("=" * 60)
    print(f"Type: {node.node_type}")
    print(f"Name: {node.name}")
    print(
        f"Lines: "
        f"{node.start_line}-{node.end_line}"
    )
    print("Source:")
    print(node.source_code)
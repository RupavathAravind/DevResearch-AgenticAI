from dataclasses import dataclass

from app.services.code_parser import CodeNode, CodeParser
from app.services.repository_inspector import FileInfo


@dataclass
class CodeChunk:
    file_path: str
    language: str
    file_type: str
    node_type: str
    name: str | None
    start_line: int
    end_line: int
    content: str


class CodeChunker:
    """
    Converts source files into searchable code chunks.

    Python files are split along classes and functions, and the remaining
    module-level code (settings, constants, routes) gets its own chunks.
    Other files are split into overlapping line windows.
    """

    WINDOW_LINES = 60
    WINDOW_OVERLAP = 10

    def chunk_file(
        self,
        file_info: FileInfo,
        content: str,
        parser: CodeParser | None = None,
    ) -> list[CodeChunk]:
        if not content.strip():
            return []

        lines = content.split("\n")

        if file_info.language == "python" and parser is not None:
            nodes = parser.parse(content, "python")
            chunks = self.create_chunks(file_info, nodes)
            chunks += self._uncovered_chunks(file_info, lines, nodes)
            return sorted(chunks, key=lambda chunk: chunk.start_line)

        return self._windows(file_info, lines, 1, len(lines), "block")

    def create_chunks(
        self,
        file_info: FileInfo,
        nodes: list[CodeNode],
    ) -> list[CodeChunk]:
        return [
            CodeChunk(
                file_path=file_info.path,
                language=file_info.language,
                file_type=file_info.file_type,
                node_type=self._normalize_node_type(node.node_type),
                name=node.name[:255] if node.name else None,
                start_line=node.start_line,
                end_line=node.end_line,
                content=node.source_code,
            )
            for node in nodes
        ]

    def _uncovered_chunks(
        self,
        file_info: FileInfo,
        lines: list[str],
        nodes: list[CodeNode],
    ) -> list[CodeChunk]:
        covered: set[int] = set()
        for node in nodes:
            covered.update(range(node.start_line, node.end_line + 1))

        chunks: list[CodeChunk] = []
        start: int | None = None

        for number in range(1, len(lines) + 2):
            is_free = number <= len(lines) and number not in covered
            if is_free and start is None:
                start = number
            elif not is_free and start is not None:
                chunks += self._windows(
                    file_info, lines, start, number - 1, "module"
                )
                start = None

        return chunks

    def _windows(
        self,
        file_info: FileInfo,
        lines: list[str],
        first: int,
        last: int,
        node_type: str,
    ) -> list[CodeChunk]:
        chunks: list[CodeChunk] = []
        start = first

        while start <= last:
            end = min(start + self.WINDOW_LINES - 1, last)
            content = "\n".join(lines[start - 1 : end])

            if content.strip():
                chunks.append(
                    CodeChunk(
                        file_path=file_info.path,
                        language=file_info.language,
                        file_type=file_info.file_type,
                        node_type=node_type,
                        name=None,
                        start_line=start,
                        end_line=end,
                        content=content,
                    )
                )

            if end == last:
                break
            start = end - self.WINDOW_OVERLAP + 1

        return chunks

    def _normalize_node_type(self, node_type: str) -> str:
        mapping = {
            "class_definition": "class",
            "function_definition": "function",
        }
        return mapping.get(node_type, node_type)

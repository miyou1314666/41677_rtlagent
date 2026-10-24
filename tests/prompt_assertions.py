"""Independent assertions for the model-only numbered source view."""


def assert_numbered_source(case, prompt, source):
    marker = "## Current source\n```text\n"
    case.assertEqual(prompt.count(marker), 1)
    body = prompt.split(marker, 1)[1].split("\n```", 1)[0]
    rows = body.split("\n")
    recovered = []
    for number, row in enumerate(rows, 1):
        prefix, separator, code = row.partition(" | ")
        case.assertEqual(separator, " | ")
        case.assertEqual(prefix, str(number))
        recovered.append(code)
    expected = source.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    case.assertEqual("\n".join(recovered), expected)
    return body

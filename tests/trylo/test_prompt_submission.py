import asyncio
import json

from fodex_trylo.mcp_server import create_server
from fodex_trylo.service import Service
from fodex_trylo.config import Config


def test_mcp_preserves_original_counter_prompt(tmp_path, monkeypatch):
    config_file = tmp_path / 'mock.json'
    config_file.write_text(json.dumps({'backend': 'mock', 'runtime_root': 'runtime'}))
    service = Service(Config.load(config_file))
    monkeypatch.setattr('fodex_trylo.service.can_spawn_independently', lambda: False)
    server = create_server(service)
    prompt = ('Implement a module named TopModule with the following interface.\n'
              ' - input clk\n - input reset\n - output q (10 bits)\n\n'
              'Count from 0 to 999 inclusive. Positive clock edge; active high '
              'synchronous reset to 0.\n')

    async def exercise():
        tools = await server.list_tools()
        submit = next(tool for tool in tools if tool.name == 'fodex_submit')
        assert 'interface' not in submit.inputSchema['properties']
        await server.call_tool('fodex_submit', {'prompt': prompt, 'nonce': 'counter'})

    asyncio.run(exercise())
    rows = service.store.list_jobs()
    assert len(rows) == 1
    task = service.config.runtime_root / rows[0]['id'] / 'input'
    assert (task / 'prompt.txt').read_bytes() == prompt.encode('utf-8')
    assert (task / 'interface.txt').read_bytes() == b''

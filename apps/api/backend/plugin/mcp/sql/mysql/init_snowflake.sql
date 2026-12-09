insert into sys_menu (id, title, name, path, sort, icon, type, perms, status, display, link, remark, parent_id, created_time, updated_time)
values
(2210000000000000016, 'MCP 接入', 'McpAccess', '/mcp', 9, 'mdi:connection', 0, null, 1, 1, '', null, null, now(), null),
(2210000000000000004, '调用日志', 'AiToolLog', '/ai/tool-log', 3, 'mdi:history', 1, null, 1, 1, '', null, 2210000000000000016, now(), null),
(2210000000000000010, '查询', 'QueryAiToolLog', null, 0, null, 2, 'mcp:log:list,ai:log:list', 1, 0, '', null, 2210000000000000004, now(), null),
(2210000000000000011, 'MCP 凭据', 'AiMcpClient', '/ai/mcp-client', 4, 'mdi:connection', 1, null, 1, 1, '', null, 2210000000000000016, now(), null),
(2210000000000000012, '查询', 'QueryAiMcpClient', null, 0, null, 2, 'mcp:client:list,ai:mcp:list', 1, 0, '', null, 2210000000000000011, now(), null),
(2210000000000000013, '新增', 'AddAiMcpClient', null, 1, null, 2, 'mcp:client:add,ai:mcp:add', 1, 0, '', null, 2210000000000000011, now(), null),
(2210000000000000014, '修改', 'EditAiMcpClient', null, 2, null, 2, 'mcp:client:edit,ai:mcp:edit', 1, 0, '', null, 2210000000000000011, now(), null),
(2210000000000000015, '删除', 'DeleteAiMcpClient', null, 3, null, 2, 'mcp:client:del,ai:mcp:del', 1, 0, '', null, 2210000000000000011, now(), null);

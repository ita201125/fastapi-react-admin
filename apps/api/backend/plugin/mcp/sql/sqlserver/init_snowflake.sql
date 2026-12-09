INSERT INTO sys_menu (id, title, name, path, sort, icon, type, perms, status, display, link, remark, parent_id, created_time, updated_time)
VALUES
(2210000000000000016, N'MCP 接入', 'McpAccess', '/mcp', 9, 'mdi:connection', 0, NULL, 1, 1, '', NULL, NULL, SYSDATETIMEOFFSET(), NULL),
(2210000000000000004, N'调用日志', 'AiToolLog', '/ai/tool-log', 3, 'mdi:history', 1, NULL, 1, 1, '', NULL, 2210000000000000016, SYSDATETIMEOFFSET(), NULL),
(2210000000000000010, N'查询', 'QueryAiToolLog', NULL, 0, NULL, 2, 'mcp:log:list,ai:log:list', 1, 0, '', NULL, 2210000000000000004, SYSDATETIMEOFFSET(), NULL),
(2210000000000000011, N'MCP 凭据', 'AiMcpClient', '/ai/mcp-client', 4, 'mdi:connection', 1, NULL, 1, 1, '', NULL, 2210000000000000016, SYSDATETIMEOFFSET(), NULL),
(2210000000000000012, N'查询', 'QueryAiMcpClient', NULL, 0, NULL, 2, 'mcp:client:list,ai:mcp:list', 1, 0, '', NULL, 2210000000000000011, SYSDATETIMEOFFSET(), NULL),
(2210000000000000013, N'新增', 'AddAiMcpClient', NULL, 1, NULL, 2, 'mcp:client:add,ai:mcp:add', 1, 0, '', NULL, 2210000000000000011, SYSDATETIMEOFFSET(), NULL),
(2210000000000000014, N'修改', 'EditAiMcpClient', NULL, 2, NULL, 2, 'mcp:client:edit,ai:mcp:edit', 1, 0, '', NULL, 2210000000000000011, SYSDATETIMEOFFSET(), NULL),
(2210000000000000015, N'删除', 'DeleteAiMcpClient', NULL, 3, NULL, 2, 'mcp:client:del,ai:mcp:del', 1, 0, '', NULL, 2210000000000000011, SYSDATETIMEOFFSET(), NULL);

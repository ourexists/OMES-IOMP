-- 系统中心下增加 AI 配置菜单。配置存在 t_system_config.config_key = ai。
-- 执行后重新登录，菜单才会出现。

INSERT INTO "public"."p_ucenter_permission" (
  "id", "revision", "created_time", "updated_time",
  "name", "i18n", "code", "pcode", "ppcode",
  "strategy", "icon", "component", "url", "sort_no", "type",
  "description", "internal_or_external", "platform", "keep_alive"
) VALUES (
  '2069000000000000003', 0, NOW(), NOW(),
  E'\u0041\u0049\u914D\u7F6E', 'menu.aiSystemConfig', '005007', '005', ';005;',
  0, 'SettingOutlined', NULL, '/view/ai_system_config', 11, 0,
  E'\u0041\u0049\u6A21\u578B\u4E0E\u68C0\u7D22\u53C2\u6570', 0, 'mes-edge', false
) ON CONFLICT ("id") DO NOTHING;

INSERT INTO "public"."r_ucenter_role_permission" ("role_id", "permission_id")
SELECT rp.role_id, '2069000000000000003'
FROM "public"."r_ucenter_role_permission" rp
WHERE rp.permission_id = '2069000000000000002'
  AND NOT EXISTS (
    SELECT 1 FROM "public"."r_ucenter_role_permission" x
    WHERE x.role_id = rp.role_id AND x.permission_id = '2069000000000000003'
  );

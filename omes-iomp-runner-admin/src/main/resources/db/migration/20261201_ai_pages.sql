-- 把已有的 AI 菜单从旧 Next 前端（:3000）改到管理端页面。
UPDATE "public"."p_ucenter_permission"
SET "url" = '/view/ai_chat',
    "internal_or_external" = 0,
    "updated_time" = NOW()
WHERE "id" = '2046170545979875330'
   OR "url" IN ('http://127.0.0.1:3000', 'http://localhost:3000');

UPDATE "public"."p_ucenter_permission"
SET "url" = '/view/ai_knowledge',
    "internal_or_external" = 0,
    "updated_time" = NOW()
WHERE "id" = '2046227349002743810'
   OR "url" IN ('http://127.0.0.1:3000/knowledge', 'http://localhost:3000/knowledge');

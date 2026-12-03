package com.ourexists.omes.portal.device.cache;

import org.springframework.data.redis.connection.RedisConnection;
import org.springframework.data.redis.connection.ReturnType;
import org.springframework.data.redis.core.RedisCallback;
import org.springframework.data.redis.core.RedisTemplate;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.script.DefaultRedisScript;
import org.springframework.data.redis.serializer.RedisSerializer;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.List;

/**
 * 设备实时缓存与 id / gw 索引 / 状态 ZSET 的一次性原子写入（Redis Lua）。
 * <p>Redis Cluster 要求脚本内访问的 key 落在同一 slot；调用方须使用同一 {@code {tenantId}} hash tag。
 * <p>主缓存 payload 仍走 Jackson；编号、标志、分数用原始 UTF-8，避免被值序列化加引号后 ZADD 成员对不上。
 */
public final class EquipRealtimeRedisLua {

    private static final DefaultRedisScript<Long> UPSERT_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<Long> REMOVE_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<Long> CLEAR_TENANT_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<Long> STRUCTURE_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<Long> INTERCARD_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<String> SUM_INTERCARD_SCRIPT = new DefaultRedisScript<>();
    private static final DefaultRedisScript<List> SLICE_SCRIPT = new DefaultRedisScript<>();

    static {
        UPSERT_SCRIPT.setScriptText("""
                redis.call('SET', KEYS[1], ARGV[1])
                if ARGV[2] ~= '' then
                  redis.call('HSET', KEYS[2], ARGV[2], ARGV[3])
                end
                if ARGV[4] == '1' then
                  redis.call('SREM', KEYS[3], ARGV[3])
                end
                if ARGV[5] == '1' then
                  redis.call('SADD', KEYS[4], ARGV[3])
                end
                if ARGV[6] == '1' then
                  redis.call('ZADD', KEYS[5], tonumber(ARGV[7]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[5], ARGV[3])
                end
                if ARGV[8] == '1' then
                  redis.call('ZADD', KEYS[6], tonumber(ARGV[9]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[6], ARGV[3])
                end
                if ARGV[10] == '1' then
                  redis.call('ZADD', KEYS[7], tonumber(ARGV[11]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[7], ARGV[3])
                end
                if ARGV[12] == '1' then
                  redis.call('ZADD', KEYS[8], tonumber(ARGV[13]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[8], ARGV[3])
                end
                if ARGV[14] == '1' then
                  redis.call('ZADD', KEYS[9], tonumber(ARGV[15]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[9], ARGV[3])
                end
                if ARGV[16] == '1' then
                  redis.call('ZADD', KEYS[10], tonumber(ARGV[17]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[10], ARGV[3])
                end
                if ARGV[18] == '1' then
                  redis.call('ZADD', KEYS[11], tonumber(ARGV[19]), ARGV[3])
                else
                  redis.call('ZREM', KEYS[11], ARGV[3])
                end
                return 1
                """);
        UPSERT_SCRIPT.setResultType(Long.class);

        REMOVE_SCRIPT.setScriptText("""
                redis.call('DEL', KEYS[1])
                if ARGV[1] ~= '' then
                  redis.call('HDEL', KEYS[2], ARGV[1])
                end
                if ARGV[3] == '1' then
                  redis.call('SREM', KEYS[3], ARGV[2])
                end
                redis.call('ZREM', KEYS[4], ARGV[2])
                redis.call('ZREM', KEYS[5], ARGV[2])
                redis.call('ZREM', KEYS[6], ARGV[2])
                redis.call('ZREM', KEYS[7], ARGV[2])
                redis.call('ZREM', KEYS[8], ARGV[2])
                redis.call('ZREM', KEYS[9], ARGV[2])
                redis.call('ZREM', KEYS[10], ARGV[2])
                return 1
                """);
        REMOVE_SCRIPT.setResultType(Long.class);

        CLEAR_TENANT_SCRIPT.setScriptText("""
                local function del_by_pattern(pattern)
                  local cursor = '0'
                  repeat
                    local reply = redis.call('SCAN', cursor, 'MATCH', pattern, 'COUNT', 500)
                    cursor = reply[1]
                    local ks = reply[2]
                    for i = 1, #ks do
                      redis.call('DEL', ks[i])
                    end
                  until cursor == '0'
                end
                del_by_pattern(ARGV[1])
                redis.call('DEL', KEYS[1])
                del_by_pattern(ARGV[2])
                redis.call('DEL', ARGV[3], ARGV[4], ARGV[5], ARGV[6], ARGV[7], ARGV[8], ARGV[9])
                del_by_pattern(ARGV[10])
                del_by_pattern(ARGV[11])
                del_by_pattern(ARGV[12])
                return 1
                """);
        CLEAR_TENANT_SCRIPT.setResultType(Long.class);

        STRUCTURE_SCRIPT.setScriptText("""
                local member = ARGV[1]
                local rem = tonumber(ARGV[2])
                for i = 1, rem do
                  redis.call('ZREM', KEYS[i], member)
                end
                for i = rem + 1, #KEYS do
                  redis.call('ZADD', KEYS[i], 0, member)
                end
                return 1
                """);
        STRUCTURE_SCRIPT.setResultType(Long.class);

        INTERCARD_SCRIPT.setScriptText("return redis.call('ZINTERCARD', #KEYS, unpack(KEYS))");
        INTERCARD_SCRIPT.setResultType(Long.class);
        // KEYS: online, run, alarm, [type], workshop...  ARGV[1]=1 时 KEYS[4] 是类型索引
        SUM_INTERCARD_SCRIPT.setScriptText("""
                local hasType = ARGV[1] == '1'
                local from = hasType and 5 or 4
                local o, r, a = 0, 0, 0
                for i = from, #KEYS do
                  if hasType then
                    o = o + redis.call('ZINTERCARD', 3, KEYS[1], KEYS[4], KEYS[i])
                    r = r + redis.call('ZINTERCARD', 3, KEYS[2], KEYS[4], KEYS[i])
                    a = a + redis.call('ZINTERCARD', 3, KEYS[3], KEYS[4], KEYS[i])
                  else
                    o = o + redis.call('ZINTERCARD', 2, KEYS[1], KEYS[i])
                    r = r + redis.call('ZINTERCARD', 2, KEYS[2], KEYS[i])
                    a = a + redis.call('ZINTERCARD', 2, KEYS[3], KEYS[i])
                  end
                end
                return o .. ',' .. r .. ',' .. a
                """);
        SUM_INTERCARD_SCRIPT.setResultType(String.class);
        // 分数从高到低取一页交集。单键直接取；多键顺着最小的集合滤。
        // shortcut: 多键深页要数过 offset 个命中，单页要跳过几十万再改成交集缓存。
        SLICE_SCRIPT.setScriptText("""
                local offset = tonumber(ARGV[1])
                local count = tonumber(ARGV[2])
                if offset == nil or offset < 0 then
                  offset = 0
                end
                if count == nil or count < 1 then
                  return {}
                end
                if #KEYS == 1 then
                  return redis.call('ZREVRANGE', KEYS[1], offset, offset + count - 1)
                end
                local smallest = 1
                local smallestCard = redis.call('ZCARD', KEYS[1])
                for i = 2, #KEYS do
                  local card = redis.call('ZCARD', KEYS[i])
                  if card < smallestCard then
                    smallest = i
                    smallestCard = card
                  end
                end
                local out = {}
                local matched = 0
                local step = 500
                local rank = 0
                while rank < smallestCard and #out < count do
                  local batchEnd = math.min(rank + step - 1, smallestCard - 1)
                  local members = redis.call('ZREVRANGE', KEYS[smallest], rank, batchEnd)
                  if #members == 0 then
                    break
                  end
                  for i = 1, #members do
                    local ok = true
                    for k = 1, #KEYS do
                      if k ~= smallest and not redis.call('ZSCORE', KEYS[k], members[i]) then
                        ok = false
                        break
                      end
                    end
                    if ok then
                      if matched >= offset then
                        out[#out + 1] = members[i]
                        if #out >= count then
                          return out
                        end
                      end
                      matched = matched + 1
                    end
                  end
                  rank = batchEnd + 1
                end
                return out
                """);
        SLICE_SCRIPT.setResultType(List.class);
    }

    private EquipRealtimeRedisLua() {
    }

    /** 设备实时主缓存不过期，仅显式 remove / clear 时删除。采集与 reload 都走这里，不写场景/类型索引。 */
    static void executeUpsert(
            RedisTemplate<String, Object> redisTemplate,
            List<String> keys,
            Object equipSerializedPayload,
            String equipId,
            String selfCode,
            boolean sremOldGw,
            boolean saddNewGw,
            int onlineInIndex,
            long onlineScoreMillis,
            int runInIndex,
            long runScoreMillis,
            int alarmInIndex,
            long alarmScoreMillis,
            int offlineInIndex,
            long offlineScoreMillis,
            int runUiInIndex,
            long runUiScoreMillis,
            int stopUiInIndex,
            long stopUiScoreMillis,
            int alarmUiInIndex,
            long alarmUiScoreMillis) {
        byte[] payload = serializePayload(redisTemplate, equipSerializedPayload);
        evalRaw(redisTemplate, UPSERT_SCRIPT, keys, new byte[][]{
                payload,
                utf8(equipId),
                utf8(selfCode),
                utf8(sremOldGw ? "1" : "0"),
                utf8(saddNewGw ? "1" : "0"),
                utf8(onlineInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(onlineScoreMillis)),
                utf8(runInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(runScoreMillis)),
                utf8(alarmInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(alarmScoreMillis)),
                utf8(offlineInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(offlineScoreMillis)),
                utf8(runUiInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(runUiScoreMillis)),
                utf8(stopUiInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(stopUiScoreMillis)),
                utf8(alarmUiInIndex == 1 ? "1" : "0"),
                utf8(Long.toString(alarmUiScoreMillis))
        });
    }

    static void executeRemove(
            RedisTemplate<String, Object> redisTemplate,
            List<String> keys,
            String equipId,
            String selfCode,
            boolean sremGw) {
        evalRaw(redisTemplate, REMOVE_SCRIPT, keys, new byte[][]{
                utf8(equipId),
                utf8(selfCode),
                utf8(sremGw ? "1" : "0")
        });
    }

    /**
     * 原子清空当前租户：主缓存、id→sn、gw→sn、状态 ZSET、场景/类型索引。
     * {@code KEYS[1]} 为 id→sn，把脚本钉在租户 slot 上；SCAN 只在该节点执行。
     */
    static void executeClearTenant(
            RedisTemplate<String, Object> redisTemplate,
            String equipRealtimeKeyPattern,
            String idToSnHashKey,
            String gwToSnKeyPattern,
            String onlineZsetKey,
            String runZsetKey,
            String alarmZsetKey,
            String offlineZsetKey,
            String runUiZsetKey,
            String stopUiZsetKey,
            String alarmUiZsetKey,
            String workshopZsetPattern,
            String typeZsetPattern,
            String workshopExactPattern) {
        evalRaw(redisTemplate, CLEAR_TENANT_SCRIPT, List.of(idToSnHashKey), new byte[][]{
                utf8(equipRealtimeKeyPattern),
                utf8(gwToSnKeyPattern),
                utf8(onlineZsetKey),
                utf8(runZsetKey),
                utf8(alarmZsetKey),
                utf8(offlineZsetKey),
                utf8(runUiZsetKey),
                utf8(stopUiZsetKey),
                utf8(alarmUiZsetKey),
                utf8(workshopZsetPattern),
                utf8(typeZsetPattern),
                utf8(workshopExactPattern)
        });
    }

    /** 场景/类型索引。remCount 之前的 KEYS 做 ZREM，其余 ZADD 分数 0。 */
    static void executeStructure(StringRedisTemplate redisTemplate, List<String> keys, String selfCode, int remCount) {
        if (keys == null || keys.isEmpty()) {
            return;
        }
        redisTemplate.execute(STRUCTURE_SCRIPT, keys, selfCode, Integer.toString(remCount));
    }

    /** 多个场景索引分别与在线/运行/告警求交后相加。typeKey 为空则不按类型收窄。 */
    public static int[] sumWorkshopStates(
            StringRedisTemplate redisTemplate,
            String onlineKey,
            String runKey,
            String alarmKey,
            String typeKey,
            List<String> workshopKeys) {
        int[] hit = new int[]{0, 0, 0};
        if (workshopKeys == null || workshopKeys.isEmpty()) {
            return hit;
        }
        boolean hasType = typeKey != null && !typeKey.isBlank();
        List<String> keys = new java.util.ArrayList<>(workshopKeys.size() + 4);
        keys.add(onlineKey);
        keys.add(runKey);
        keys.add(alarmKey);
        if (hasType) {
            keys.add(typeKey);
        }
        keys.addAll(workshopKeys);
        String raw = redisTemplate.execute(SUM_INTERCARD_SCRIPT, keys, hasType ? "1" : "0");
        if (raw == null || raw.isBlank()) {
            return hit;
        }
        String[] parts = raw.split(",");
        for (int i = 0; i < parts.length && i < 3; i++) {
            try {
                hit[i] = Integer.parseInt(parts[i].trim());
            } catch (NumberFormatException ignored) {
                hit[i] = 0;
            }
        }
        return hit;
    }

    public static Long executeIntercard(StringRedisTemplate redisTemplate, List<String> keys) {
        if (keys == null || keys.isEmpty()) {
            return 0L;
        }
        if (keys.size() == 1) {
            return redisTemplate.opsForZSet().zCard(keys.get(0));
        }
        return redisTemplate.execute(INTERCARD_SCRIPT, keys);
    }

    /** 状态索引按分数从高到低的一页成员。分数 0 仍算在集里。 */
    public static List<String> sliceDesc(StringRedisTemplate redisTemplate, List<String> keys, long offset, int count) {
        if (keys == null || keys.isEmpty() || count < 1 || offset < 0) {
            return List.of();
        }
        Object raw = redisTemplate.execute(SLICE_SCRIPT, keys, Long.toString(offset), Integer.toString(count));
        if (!(raw instanceof List<?> list) || list.isEmpty()) {
            return List.of();
        }
        List<String> codes = new java.util.ArrayList<>(list.size());
        for (Object item : list) {
            if (item instanceof byte[] bytes) {
                codes.add(new String(bytes, StandardCharsets.UTF_8));
            } else if (item != null) {
                codes.add(item.toString());
            }
        }
        return codes;
    }

    private static byte[] serializePayload(RedisTemplate<String, Object> redisTemplate, Object payload) {
        RedisSerializer<Object> serializer = valueSerializer(redisTemplate);
        byte[] bytes = serializer == null ? null : serializer.serialize(payload);
        return bytes == null ? new byte[0] : bytes;
    }

    @SuppressWarnings("unchecked")
    private static RedisSerializer<Object> valueSerializer(RedisTemplate<String, Object> redisTemplate) {
        return (RedisSerializer<Object>) redisTemplate.getValueSerializer();
    }

    private static void evalRaw(
            RedisTemplate<String, ?> template,
            DefaultRedisScript<Long> script,
            List<String> keys,
            byte[][] args) {
        byte[][] keysAndArgs = new byte[keys.size() + args.length][];
        int index = 0;
        RedisSerializer<String> keySerializer = stringSerializer(template.getKeySerializer(), template);
        for (String key : keys) {
            keysAndArgs[index++] = keySerializer.serialize(key);
        }
        System.arraycopy(args, 0, keysAndArgs, index, args.length);
        byte[] scriptBytes = template.getStringSerializer().serialize(script.getScriptAsString());
        int keySize = keys.size();
        template.execute((RedisCallback<Object>) connection -> eval(connection, script, scriptBytes, keySize, keysAndArgs));
    }

    private static Object eval(RedisConnection connection, DefaultRedisScript<Long> script, byte[] scriptBytes, int keySize, byte[][] keysAndArgs) {
        try {
            connection.evalSha(script.getSha1(), ReturnType.INTEGER, keySize, keysAndArgs);
        } catch (RuntimeException ex) {
            if (!containsNoScript(ex)) {
                throw ex;
            }
            connection.eval(scriptBytes, ReturnType.INTEGER, keySize, keysAndArgs);
        }
        return null;
    }

    private static boolean containsNoScript(Throwable error) {
        Throwable current = error;
        while (current != null) {
            String message = current.getMessage();
            if (message != null && message.contains("NOSCRIPT")) {
                return true;
            }
            current = current.getCause();
        }
        return false;
    }

    @SuppressWarnings("unchecked")
    private static RedisSerializer<String> stringSerializer(RedisSerializer<?> candidate, RedisTemplate<String, ?> template) {
        if (candidate != null) {
            return (RedisSerializer<String>) candidate;
        }
        return template.getStringSerializer();
    }

    private static byte[] utf8(String value) {
        return (value == null ? "" : value).getBytes(StandardCharsets.UTF_8);
    }

    static List<String> upsertKeys(
            String mainKey,
            String idHash,
            String oldGwKey,
            String newGwKey,
            String tenantId) {
        return Arrays.asList(
                mainKey,
                idHash,
                oldGwKey,
                newGwKey,
                EquipRealtimeRedisKeys.online(tenantId),
                EquipRealtimeRedisKeys.run(tenantId),
                EquipRealtimeRedisKeys.alarm(tenantId),
                EquipRealtimeRedisKeys.offline(tenantId),
                EquipRealtimeRedisKeys.runUi(tenantId),
                EquipRealtimeRedisKeys.stopUi(tenantId),
                EquipRealtimeRedisKeys.alarmUi(tenantId));
    }
}

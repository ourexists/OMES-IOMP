package com.ourexists.omes.portal.device.cache;

/**
 * 设备实时 Redis 键。全部带 {@code {tenantId}} hash tag，与 Lua 落在同一 slot。
 */
public final class EquipRealtimeRedisKeys {

    private EquipRealtimeRedisKeys() {
    }

    public static String cacheName(String tenantId) {
        return "{" + tenantId + "}equip_realtime_" + tenantId;
    }

    public static String main(String tenantId, String selfCode) {
        return cacheName(tenantId) + "::" + selfCode;
    }

    public static String idToSn(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:id2sn";
    }

    public static String gwToSn(String tenantId, String gwId) {
        return "{" + tenantId + "}omes:equip_rt:gw2sn:" + gwId;
    }

    public static String gwPattern(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:gw2sn:*";
    }

    public static String online(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_online";
    }

    public static String run(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_run";
    }

    public static String alarm(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_alarm";
    }

    /** 非在线（含从未上报）。 */
    public static String offline(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_offline";
    }

    /** 在线且 runState==1。 */
    public static String runUi(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_run_ui";
    }

    /** 在线且 runState==0。 */
    public static String stopUi(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_stop_ui";
    }

    /** 在线且 alarmState==1。 */
    public static String alarmUi(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_alarm_ui";
    }

    public static String workshop(String tenantId, String workshopSelfCode) {
        return "{" + tenantId + "}omes:equip_rt:z_ws:" + workshopSelfCode;
    }

    public static String workshopPattern(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_ws:*";
    }

    /** 只含直接挂在该场景上的设备，不含下级。地图按末级场景计数用这个。 */
    public static String workshopExact(String tenantId, String workshopSelfCode) {
        return "{" + tenantId + "}omes:equip_rt:z_wex:" + workshopSelfCode;
    }

    public static String workshopExactPattern(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_wex:*";
    }

    public static String type(String tenantId, String productCode) {
        return "{" + tenantId + "}omes:equip_rt:z_type:" + productCode;
    }

    public static String typePattern(String tenantId) {
        return "{" + tenantId + "}omes:equip_rt:z_type:*";
    }

    public static String countCache(String tenantId, String digest) {
        return "{" + tenantId + "}omes:equip_rt:cnt:" + digest;
    }

    /** 设备编号 → 租户。不进 Lua，避免和带 hash tag 的租户键跨 slot。 */
    public static String snTenant() {
        return "omes:equip_rt:sn2tenant";
    }
}

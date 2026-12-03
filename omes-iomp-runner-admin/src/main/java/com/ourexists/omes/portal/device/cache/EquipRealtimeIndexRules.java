package com.ourexists.omes.portal.device.cache;

/**
 * 实时列表用的状态判定与分页门槛。纯函数，方便对照页面口径。
 */
public final class EquipRealtimeIndexRules {

    public static final int MEMBER_IN_LIMIT = 8000;
    public static final int SCAN_BATCH = 200;
    public static final int SCAN_MAX_ROWS = 5000;
    public static final int PAGE_SIZE_DEFAULT = 24;
    public static final int PAGE_SIZE_MAX = 48;
    public static final int ATTR_PREVIEW = 4;
    public static final int ALARM_TEXT_MAX = 20;
    public static final int COUNT_CACHE_SECONDS = 10;

    private EquipRealtimeIndexRules() {
    }

    public static int as01(boolean value) {
        return value ? 1 : 0;
    }

    /** 与原 z_online / z_run / z_alarm 一致：仅 state==1 才进索引。 */
    public static boolean flagOn(Integer state) {
        return state != null && state == 1;
    }

    public static boolean isOnline(Integer onlineState) {
        return flagOn(onlineState);
    }

    /** 非在线，含 null / 0 / 从未上报。 */
    public static boolean inOffline(Integer onlineState) {
        return !isOnline(onlineState);
    }

    public static boolean inRunUi(Integer onlineState, Integer runState) {
        return isOnline(onlineState) && runState != null && runState == 1;
    }

    public static boolean inStopUi(Integer onlineState, Integer runState) {
        return isOnline(onlineState) && runState != null && runState == 0;
    }

    public static boolean inAlarmUi(Integer onlineState, Integer alarmState) {
        return isOnline(onlineState) && alarmState != null && alarmState == 1;
    }

    public static int clampPage(Integer page) {
        if (page == null || page < 1) {
            return 1;
        }
        return page;
    }

    public static int clampPageSize(Integer pageSize) {
        int size = pageSize == null ? PAGE_SIZE_DEFAULT : pageSize;
        if (size < 1) {
            return 1;
        }
        if (size > PAGE_SIZE_MAX) {
            return PAGE_SIZE_MAX;
        }
        return size;
    }

    /**
     * 有精确编号走单行；状态集不超过门槛且没有名称模糊走成员交 SQL；其余按 id 分批扫描。
     */
    public static PageBranch pageBranch(boolean exactSelfCode, boolean nameLike, long stateCardinality) {
        if (exactSelfCode) {
            return PageBranch.EXACT_SELF_CODE;
        }
        if (!nameLike && stateCardinality <= MEMBER_IN_LIMIT) {
            return PageBranch.MEMBER_IN;
        }
        return PageBranch.SCAN;
    }

    public enum PageBranch {
        EXACT_SELF_CODE,
        MEMBER_IN,
        SCAN
    }
}

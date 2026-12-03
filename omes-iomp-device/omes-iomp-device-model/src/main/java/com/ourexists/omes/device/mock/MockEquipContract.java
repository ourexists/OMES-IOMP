package com.ourexists.omes.device.mock;

/**
 * 模拟设备与 Admin 档案共用的编号和报文键。MQTT 为 flat：设备编码取 code。
 */
public final class MockEquipContract {

    public static final String PRODUCT_CODE = "MOCK-PUMP";
    public static final String MODEL_CODE = "STD";
    public static final String GATEWAY_NAME = "mock-emqx";
    public static final String SITE_CODE = "MOCK-SITE";
    public static final String TOPIC = "omes/mock/equip";
    public static final String BROKER = "tcp://127.0.0.1:1883";
    public static final int DEFAULT_COUNT = 40_000;
    /** 每条产线 1000 台，4 万台是 40 条产线。 */
    public static final int PER_LINE = 1000;
    public static final int LINES_PER_AREA = 10;
    /** 发送端抬到该值即命中「温度过高」。正常读数保持在阈值以下。 */
    public static final String ALARM_TEMP_NAME = "温度过高";
    public static final String ALARM_TEMP_LIMIT = "80";
    public static final double ALARM_TEMP = 90;

    public static final String KEY_CODE = "code";
    public static final String KEY_TIME = "time";
    public static final String KEY_RUN = "run";
    public static final String KEY_TEMP = "temp";
    public static final String KEY_PRESSURE = "pressure";
    public static final String KEY_LEVEL = "level";

    private MockEquipContract() {
    }

    /** 1-based，MOCK0001 起。 */
    public static String deviceCode(int index1) {
        return String.format("MOCK%04d", index1);
    }

    public static String areaCode(int area1) {
        return String.format("MOCK-A%02d", area1);
    }

    public static String lineCode(int line1) {
        return String.format("MOCK-L%03d", line1);
    }

    public static int lineCount(int devices) {
        return (devices + PER_LINE - 1) / PER_LINE;
    }

    public static int areaCount(int devices) {
        int lines = lineCount(devices);
        return (lines + LINES_PER_AREA - 1) / LINES_PER_AREA;
    }

    /** 0-based 设备下标所在产线。 */
    public static int lineOfDevice(int index0) {
        return index0 / PER_LINE;
    }
}

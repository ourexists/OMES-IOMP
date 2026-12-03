package com.ourexists.omes.mock;

/** Admin MQTT flat 解析认的单台设备报文。编码和时间不含引号。 */
public final class MockEquipPayload {

    private MockEquipPayload() {
    }

    public static String json(String code, String time, int run, double temp, double pressure, double level) {
        return "{"
                + "\"code\":\"" + code + "\","
                + "\"time\":\"" + time + "\","
                + "\"run\":" + run + ","
                + "\"temp\":" + temp + ","
                + "\"pressure\":" + pressure + ","
                + "\"level\":" + level
                + "}";
    }
}

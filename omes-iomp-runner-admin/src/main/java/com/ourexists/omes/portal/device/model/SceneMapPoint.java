package com.ourexists.omes.portal.device.model;

import lombok.Getter;
import lombok.Setter;

/**
 * 地图上的一个场景点。坐标是场景的数字经纬度，不是设备自己的点。
 */
@Getter
@Setter
public class SceneMapPoint {

    private String sceneCode;

    private String sceneName;

    private double lng;

    private double lat;

    private int total;

    private int online;

    private int offline;

    private int running;

    private int stopped;

    private int alarm;

    /** 网格聚合点里的设备台数。单个场景不填，设备数用 total。 */
    private int devices;

    /** 网格聚合点，不是单个场景。total 是视野格子里的场景数。 */
    private boolean clustered;
}

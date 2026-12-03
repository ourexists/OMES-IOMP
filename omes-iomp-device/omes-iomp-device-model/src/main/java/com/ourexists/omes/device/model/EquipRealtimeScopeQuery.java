package com.ourexists.omes.device.model;

import lombok.Getter;
import lombok.Setter;
import lombok.experimental.Accessors;

import java.util.List;

/**
 * 实时列表的库侧范围。不含在线/运行等状态（状态在 Redis）。
 * workshopCodes 为 null 表示不按场景收窄；空列表表示无命中。
 */
@Getter
@Setter
@Accessors(chain = true)
public class EquipRealtimeScopeQuery {

    private String name;

    private String selfCode;

    private String type;

    private List<String> workshopCodes;

    private List<String> selfCodes;
}

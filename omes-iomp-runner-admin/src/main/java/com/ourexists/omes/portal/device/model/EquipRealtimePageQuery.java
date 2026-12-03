package com.ourexists.omes.portal.device.model;

import lombok.Getter;
import lombok.Setter;

/**
 * 实时列表分页。不继承 PageQuery，避免 requirePage=false 把 pageSize 抬成 Integer.MAX_VALUE。
 */
@Getter
@Setter
public class EquipRealtimePageQuery {

    private Integer page = 1;

    private Integer pageSize = 24;

    private String workshopCode;

    private Boolean needWorkshopCascade = true;

    private String name;

    private String selfCode;

    private String type;

    /** 空、online、offline、run、stop、alarm */
    private String state;

    private Boolean limitUserWorkshop = false;
}

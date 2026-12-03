package com.ourexists.omes.device.model;

import lombok.Getter;
import lombok.Setter;

@Getter
@Setter
public class EquipHealthSummaryDto {

    private int healthy;

    private int attention;

    private int warning;

    private int fault;

    /** 没有指标时为 null */
    private Integer avgScore;
}

package com.ourexists.omes.device.model;

import lombok.Getter;
import lombok.Setter;
import lombok.experimental.Accessors;

import java.util.Date;

@Getter
@Setter
@Accessors(chain = true)
public class EquipHealthSummaryQuery {

    private Date statTime;

    private String workshopCode;

    private Boolean needWorkshopCascade;
}

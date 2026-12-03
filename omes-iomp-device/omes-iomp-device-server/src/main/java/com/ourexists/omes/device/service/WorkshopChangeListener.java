package com.ourexists.omes.device.service;

/**
 * 场景新增、修改、删除后通知门户重建内存上级链。
 */
public interface WorkshopChangeListener {

    void onWorkshopChanged();
}

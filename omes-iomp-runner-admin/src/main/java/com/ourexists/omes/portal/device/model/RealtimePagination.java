package com.ourexists.omes.portal.device.model;

import com.ourexists.era.framework.core.model.vo.Pagination;
import lombok.Getter;
import lombok.Setter;

/**
 * 框架 {@link Pagination} 没有 totalExact。子类多一个字段，Jackson 会一并写出，postPage 仍读得到 records/total。
 */
@Getter
@Setter
public class RealtimePagination extends Pagination {

    private Boolean totalExact = Boolean.TRUE;

    public RealtimePagination(int total, int current, int pageSize, boolean totalExact) {
        super(total, current, pageSize);
        this.totalExact = totalExact;
    }
}

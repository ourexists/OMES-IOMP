package com.ourexists.omes.portal.device;

import com.ourexists.era.framework.core.exceptions.EraCommonException;
import com.ourexists.era.framework.core.user.UserContext;
import com.ourexists.era.framework.core.utils.CollectionUtil;
import com.ourexists.era.framework.core.utils.RemoteHandleUtils;
import com.ourexists.omes.device.feign.WorkshopFeign;
import com.ourexists.omes.device.model.WorkshopTreeNode;
import com.ourexists.omes.ucenter.feign.RoleFeign;
import com.ourexists.omes.ucenter.role.RoleDto;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

import java.util.List;

/**
 * 与 EquipController.selectByPage / countRealtime 原来的场景权限一致：默认不限制；
 * 限制时按当前用户角色查 selectAssignTrees，没有角色或没有场景则视为无数据。
 */
@Component
public class EquipUserWorkshopLimit {

    @Autowired
    private WorkshopFeign workshopFeign;

    @Autowired
    private RoleFeign roleFeign;

    /**
     * @return null 表示不限制；空列表表示无权限；非空为授权场景 selfCode
     */
    public List<String> authorizedOrNull(Boolean limitUserWorkshop) throws EraCommonException {
        if (!Boolean.TRUE.equals(limitUserWorkshop)) {
            return null;
        }
        List<RoleDto> roleDtos = RemoteHandleUtils.getDataFormResponse(
                roleFeign.selectRoleWhichAccHoldOnly(UserContext.getUser().getId())
        );
        List<String> roleIds = roleDtos.stream().map(RoleDto::getId).toList();
        if (CollectionUtil.isBlank(roleIds)) {
            return List.of();
        }
        List<WorkshopTreeNode> workshopTreeNodes =
                RemoteHandleUtils.getDataFormResponse(workshopFeign.selectAssignTrees(roleIds, false));
        if (CollectionUtil.isBlank(workshopTreeNodes)) {
            return List.of();
        }
        return workshopTreeNodes.stream().map(WorkshopTreeNode::getSelfCode).toList();
    }
}

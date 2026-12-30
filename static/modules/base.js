// static/modules/base.js
import { api } from './api.js';
import { t } from './i18n.js';

// ========== 基地总览页 ==========
async function openBaseOverviewLegacy(returnAction) {
  let overviewHtml = '';
  try {
    const data = await api.getBaseOverview();
    const facilities = data.facilities || [];
    const resources = data.resources || {};

    let resourcesHtml = '<div class="base-resources-bar">';
    const resourceIcons = {
      '阳光': '☀️',
      '能量石': '🔋',
      '进化石': '💎',
      '强化石': '⚒️',
      '晶石': '🔮',
      '万能钥匙': '🔑',
      '觉醒之心': '❤️'
    };
    for (const [key, value] of Object.entries(resources)) {
      const icon = resourceIcons[key] || '📦';
      resourcesHtml += `
        <div class="resource-item">
          <span class="resource-icon">${icon}</span>
          <span class="resource-name">${key}</span>
          <span class="resource-amount">${value}</span>
        </div>
      `;
    }
    resourcesHtml += '</div>';

    let facilitiesHtml = '<div class="base-facilities">';
    facilities.forEach(f => {
      const facilityIcon = getFacilityIcon(f.facility_type);
      const rateText = f.output_per_hour > 0 ? `${f.output_per_hour}/${t('bs_hour')}` : t('bs_not_built');
      const captainText = f.captain_pet_id ? t('bs_captain_assigned') : t('bs_no_captain');
      const memberCount = (f.member_pet_ids || []).length;

      facilitiesHtml += `
        <div class="facility-card" data-facility-type="${f.facility_type}">
          <div class="facility-icon">${facilityIcon}</div>
          <div class="facility-info">
            <div class="facility-name">${f.facility_type} <span class="facility-level">Lv.${f.level}</span></div>
            <div class="facility-output">${t('bs_output_label')}${f.output_resource} ${rateText}</div>
            <div class="facility-crew">${captainText} · ${t('bs_crew')} ${memberCount}/3</div>
          </div>
          <div class="facility-actions">
            <button class="facility-btn collect-btn" data-facility-type="${f.facility_type}">${t('bs_collect')}</button>
            <button class="facility-btn upgrade-btn" data-facility-type="${f.facility_type}">${t('bs_upgrade')}</button>
          </div>
        </div>
      `;
    });
    facilitiesHtml += '</div>';

    overviewHtml = resourcesHtml + facilitiesHtml;
  } catch (e) {
    overviewHtml = `<div class="subpage-placeholder">${t('bs_load_failed')}${e.message}</div>`;
  }

  const contentHtml = `<div id="base-overview-container">${overviewHtml}</div>`;
  window.openSubpage(t('bs_title'), contentHtml, {
    showMore: false,
    returnAction: returnAction
  });

  function bindFacilities() {
    document.querySelectorAll('.facility-card').forEach(card => {
      card.onclick = (e) => {
        if (e.target.closest('.facility-btn')) return;
        const ftype = card.dataset.facilityType;
        openFacilityDetail(ftype, () => openBaseOverview(returnAction));
      };
    });

    document.querySelectorAll('.collect-btn').forEach(btn => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const ftype = btn.dataset.facilityType;
        try {
          const res = await api.collectBaseOutput(ftype);
          alert(`${t('bs_collect_ok')}${res.resource} × ${res.amount}`);
          openBaseOverview(returnAction);
        } catch (err) {
          alert(t('bs_collect_failed') + err.message);
        }
      };
    });

    document.querySelectorAll('.upgrade-btn').forEach(btn => {
      btn.onclick = async (e) => {
        e.stopPropagation();
        const ftype = btn.dataset.facilityType;
        try {
          const costInfo = await api.getBaseUpgradeCost(ftype);
          if (!costInfo.success) {
            alert(costInfo.message);
            return;
          }
          if (!confirm(`${t('bs_upgrade_confirm')}${costInfo.cost_resource} × ${costInfo.cost_amount}\n${t('bs_continue')}`)) return;
          const res = await api.upgradeBaseFacility(ftype);
          alert(res.message);
          // 上报新手引导动作：升级设施（Day 7）
          if (typeof window.onboarding?.report === 'function') {
            window.onboarding.report('upgrade_facility');
          }
          openBaseOverview(returnAction);
        } catch (err) {
          alert(t('bs_upgrade_failed') + err.message);
        }
      };
    });
  }

  setTimeout(bindFacilities, 100);
}

// ========== 基地主页（云宠战役） ==========
const BASE_RESOURCE_ICONS = {
  '阳光': '☀️', '能量石': '🔋', '进化石': '💎', '强化石': '⚒️',
  '晶石': '🔮', '万能钥匙': '🔑', '觉醒之心': '❤️'
};

export async function openBaseOverview(returnAction) {
  let facilities = [];
  let resources = {};
  let loadError = '';
  try {
    const data = await api.getBaseOverview();
    facilities = data.facilities || [];
    resources = data.resources || {};
  } catch (e) {
    loadError = e && e.message ? e.message : String(e);
  }

  const resourceKeys = Object.keys(resources);
  const resourceHtml = resourceKeys.map(function (key) {
    return `<div class="base-resource-chip"><span>${BASE_RESOURCE_ICONS[key] || '📦'}</span>
      <b>${key}</b><span>${resources[key]}</span></div>`;
  }).join('') || '<div class="base-resource-chip"><b>暂无资源</b></div>';

  const daily = {};
  facilities.forEach(function (f) {
    if (f && f.output_resource && Number(f.output_per_hour) > 0) {
      daily[f.output_resource] = (daily[f.output_resource] || 0) + Number(f.output_per_hour) * 24;
    }
  });
  const productionHtml = Object.keys(daily).map(function (key) {
    return `<div class="base-production-chip"><span>${BASE_RESOURCE_ICONS[key] || '📦'}</span>
      <b>${key}</b><span>+${daily[key].toFixed(0)}/天</span></div>`;
  }).join('') || '<div class="base-production-chip"><b>暂无产出</b></div>';

  const positions = [
    { x: 16, y: 28 }, { x: 45, y: 17 }, { x: 78, y: 27 },
    { x: 22, y: 71 }, { x: 53, y: 56 }, { x: 82, y: 74 }
  ];
  const stationsHtml = facilities.map(function (f, i) {
    const pos = positions[i % positions.length];
    const rate = Number(f.output_per_hour) > 0 ? `+${Number(f.output_per_hour).toFixed(1)}/时` : '未产出';
    return `<button class="base-station" data-facility-type="${f.facility_type}"
        style="left:${pos.x}%;top:${pos.y}%;">
        <span class="base-station-icon">${getFacilityIcon(f.facility_type)}</span>
        <span class="base-station-name">${f.facility_type}</span>
        <span class="base-station-meta">Lv.${f.level || 0} · ${rate}</span>
      </button>`;
  }).join('') || '<div class="base-map-empty">暂无基地站房</div>';

  const contentHtml = `<div class="base-home">
    <div class="base-home-head">
      <div><div class="base-kicker">云宠战役</div><div class="base-home-title">基地</div></div>
      <div class="base-home-sub">${facilities.length} 个站房 · 点击站房查看</div>
    </div>
    ${loadError ? `<div class="base-load-error">基地加载失败：${loadError}</div>` : ''}
    <div class="base-resource-strip">${resourceHtml}</div>
    <div class="base-production"><span class="base-production-title">每日产出</span>${productionHtml}</div>
    <div class="base-map">
      <div class="base-map-label">基地站房</div>
      ${stationsHtml}
    </div>
    <div class="base-bottom-nav">
      <button data-base-nav="base" class="active"><span>🏠</span>基地</button>
      <button data-base-nav="characters"><span>🧙</span>角色大厅</button>
      <button data-base-nav="pets"><span>🐾</span>宠物中心</button>
      <button data-base-nav="warehouse"><span>📦</span>仓库</button>
    </div>
  </div>`;

  window.openSubpage('基地', contentHtml, { showMore: false, returnAction: returnAction });

  setTimeout(function () {
    document.querySelectorAll('.base-station').forEach(function (el) {
      el.onclick = function () {
        const ftype = el.dataset.facilityType;
        if (ftype && typeof openFacilityDetail === 'function') {
          openFacilityDetail(ftype, () => openBaseOverview(returnAction));
        }
      };
    });
    document.querySelectorAll('[data-base-nav]').forEach(function (btn) {
      btn.onclick = function () {
        const tab = btn.dataset.baseNav;
        if (tab === 'characters' && typeof window.openCharacterHall === 'function') {
          window.openCharacterHall(() => openBaseOverview(returnAction));
        } else if (tab === 'pets' && typeof window.openPetList === 'function') {
          window.openPetList(() => openBaseOverview(returnAction));
        } else if (tab === 'warehouse' && typeof window.openBaseWarehouse === 'function') {
          window.openBaseWarehouse(() => openBaseOverview(returnAction));
        } else {
          openBaseOverview(returnAction);
        }
      };
    });
  }, 0);
}

export async function openCharacterHall(returnAction) {
  let icons = [];
  try {
    const resp = await fetch('/static/assets/wisdom/users/manifest.json');
    const data = await resp.json();
    icons = data.icons || [];
  } catch (e) {}
  const camps = ['植物', '海洋', '动物', '虫群', '飞行', '冰基', '硅基'];
  const rarities = ['C', 'B', 'A', 'S', 'SR', 'SSR', 'S', 'SSR', 'A', 'S', 'SR', 'SSR', 'S', 'SSR'];
  const roles = icons.map(function (item, i) {
    return {
      id: String(item.id || ('yc_' + i)),
      name: '云宠角色 ' + String(i + 1).padStart(2, '0'),
      avatar: item.icon,
      camp: camps[i % camps.length],
      rarity: rarities[i % rarities.length]
    };
  });
  const selected = localStorage.getItem('sases_yunchong_character') || (roles[0] ? roles[0].id : '');
  const cards = roles.map(function (r) {
    const on = r.id === selected;
    return `<button class="yc-char-card ${on ? 'selected' : ''}" data-char-id="${r.id}">
      <img src="${r.avatar}" alt="${r.name}" loading="lazy">
      <span class="yc-char-name">${r.name}</span>
      <span class="yc-char-meta">${r.camp} · ${r.rarity}</span>
      ${on ? '<span class="yc-char-selected">当前</span>' : ''}
    </button>`;
  }).join('');
  const current = roles.find(function (r) { return r.id === selected; });
  const contentHtml = `<div class="yc-character-hall">
    <div class="yc-character-head">
      <div><div class="yc-character-kicker">云宠战役</div><div class="yc-character-title">角色大厅</div></div>
      <div class="yc-character-current">${current ? '当前：' + current.name : '未选择'}</div>
    </div>
    <div class="yc-character-hint">用户选择自己的角色；未选择时显示推荐角色。角色不等同于真实探索者。</div>
    <div class="yc-character-grid">${cards || '<div class="subpage-placeholder">暂无角色</div>'}</div>
  </div>`;
  window.openSubpage('角色大厅', contentHtml, { showMore: false, returnAction: returnAction });
  setTimeout(function () {
    document.querySelectorAll('.yc-char-card').forEach(function (card) {
      card.onclick = function () {
        localStorage.setItem('sases_yunchong_character', String(card.dataset.charId || ''));
        openCharacterHall(returnAction);
      };
    });
  }, 0);
}

export async function openBaseWarehouse(returnAction) {
  let resources = {};
  try {
    const data = await api.getBaseOverview();
    resources = data.resources || {};
  } catch (e) {}
  const cards = Object.keys(resources).map(function (key) {
    return `<div class="base-warehouse-item"><span class="base-warehouse-icon">${BASE_RESOURCE_ICONS[key] || '📦'}</span>
      <b>${key}</b><span>${resources[key]}</span></div>`;
  }).join('') || '<div class="subpage-placeholder">仓库暂无资源</div>';
  const contentHtml = `<div class="base-warehouse">
    <div class="base-warehouse-title">仓库</div>
    <div class="base-warehouse-hint">当前展示基地现有资源；物品/碎片模型后续扩展。</div>
    <div class="base-warehouse-grid">${cards}</div>
  </div>`;
  window.openSubpage('仓库', contentHtml, { showMore: false, returnAction: returnAction });
}

// ========== 设施详情页 ==========
export async function openFacilityDetail(facilityType, returnAction) {
  let facility = null;
  let petsData = null;
  try {
    facility = await api.getBaseFacility(facilityType);
    const petsResp = await api.getPetList();
    petsData = petsResp.pets || [];
  } catch (e) {
    alert(t('bs_load_failed') + e.message);
    return;
  }

  const icon = getFacilityIcon(facilityType);
  const captainId = facility.captain_pet_id;
  const members = facility.member_pet_ids || [];

  let petOptionsHtml = '';
  petsData.forEach(pet => {
    const emoji = getPetEmoji(pet.camp, pet.rarity);
    const isCaptain = pet.id === captainId;
    const isMember = members.includes(pet.id);
    let statusTag = '';
    if (isCaptain) statusTag = ' <span style="color:#ff9500;">[' + t('bs_captain_tag') + ']</span>';
    else if (isMember) statusTag = ' <span style="color:#34c759;">[' + t('bs_member_tag') + ']</span>';

    petOptionsHtml += `
      <div class="pet-option-item" data-pet-id="${pet.id}">
        <span class="pet-option-emoji">${emoji}</span>
        <span class="pet-option-name">${pet.pet_name} (${pet.rarity})${statusTag}</span>
      </div>
    `;
  });

  const contentHtml = `
    <div style="text-align:center;padding:20px;">
      <div style="font-size:64px;">${icon}</div>
      <div style="font-size:20px;font-weight:600;margin-top:8px;">${facilityType}</div>
      <div style="font-size:14px;color:#888;">${t('bs_level')} ${facility.level} · ${t('bs_output')} ${facility.output_resource || t('bs_none')}</div>
    </div>
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">${t('bs_output_current')}</span><span class="menu-value">${getFacilityRate(facility)}/${t('bs_hour')}</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('bs_captain_label')}</span><span class="menu-value">${captainId ? t('bs_assigned') : t('bs_unassigned')}</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('bs_members_label')}</span><span class="menu-value">${members.length}/3</span></div>
    </div>
    <div class="section-title">${t('bs_pets_title')}</div>
    <div id="facility-pet-list" class="me-menu">
      ${petOptionsHtml || '<div class="subpage-placeholder">' + t('bs_no_pets') + '</div>'}
    </div>
  `;
  window.openSubpage(facilityType, contentHtml, {
    showMore: false,
    returnAction: returnAction
  });

  function bindPetOptions() {
    document.querySelectorAll('.pet-option-item').forEach(item => {
      item.onclick = () => {
        const petId = parseInt(item.dataset.petId);
        let action = prompt(
          `${t('bs_action_choose')}\n1. ${t('bs_action_captain')}\n2. ${t('bs_action_member')}\n3. ${t('bs_action_remove')}\n0. ${t('bs_action_cancel')}`
        );
        if (action === '1') {
          api.assignBaseCaptain(facilityType, petId).then(res => {
            if (res.success) {
              alert(t('bs_appoint_ok'));
              openFacilityDetail(facilityType, returnAction);
            } else {
              alert(res.message);
            }
          }).catch(e => alert(t('bs_appoint_failed') + e.message));
        } else if (action === '2') {
          api.assignBaseMember(facilityType, petId).then(res => {
            if (res.success) {
              alert(t('bs_add_ok'));
              openFacilityDetail(facilityType, returnAction);
            } else {
              alert(res.message);
            }
          }).catch(e => alert(t('bs_add_failed') + e.message));
        } else if (action === '3') {
          api.removeBaseMember(facilityType, petId).then(res => {
            if (res.success) {
              alert(t('bs_remove_ok'));
              openFacilityDetail(facilityType, returnAction);
            } else {
              alert(res.message);
            }
          }).catch(e => alert(t('bs_remove_failed') + e.message));
        }
      };
    });
  }

  setTimeout(bindPetOptions, 100);
}

// ========== 工具函数 ==========
function getFacilityIcon(facilityType) {
  const icons = {
    '补给站': '🔋',
    '采集站': '☀️',
    '进化站': '💎',
    '强化站': '⚒️',
    '结晶站': '🔮',
    '通讯站': '📡'
  };
  return icons[facilityType] || '🏭';
}

function getFacilityRate(facility) {
  if (!facility || facility.level === 0) return '0';
  const base = facility.output_per_hour || 0;
  return base.toFixed(2);
}

function getPetEmoji(camp, rarity) {
  const campEmoji = {
    '植物': '🌱',
    '海洋': '🐟',
    '动物': '🐱',
    '菌群': '🍄',
    '飞行': '🦅',
    '碳基': '🔥',
    '硅基': '💎'
  };
  const rarityUpgrade = {
    'C': '',
    'B': '',
    'A': '✨',
    'S': '🌟',
    'SR': '💫',
    'SSR': '👑'
  };
  return (campEmoji[camp] || '❓') + (rarityUpgrade[rarity] || '');
}

window.openBaseOverview = openBaseOverview;
window.openFacilityDetail = openFacilityDetail;
window.openCharacterHall = openCharacterHall;
window.openBaseWarehouse = openBaseWarehouse;
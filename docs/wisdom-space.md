# 智维空间开关

当前默认开启；这是临时开关，不是删除功能。

## 默认

```env
SASES_ZHIWEI_ENABLED=1
```

当前行为：

```text
发现页显示入口
/wisdom-space/nodes 可用
数据、路由、宠物/基地功能保留
```

## 关闭

```env
SASES_ZHIWEI_ENABLED=0
```

并在宿主页面注入：

```js
window.SASES_ZHIWEI_ENABLED = false;
```

关闭时：

```text
发现页不显示入口
/wisdom-space/nodes 返回 404
引导第 4-7 步自动跳过
```

前端入口按 `window.SASES_ZHIWEI_ENABLED` 判断，未注入时默认开启。

## 说明

这是临时开关，不是删除功能。

数据、路由、宠物/基地功能保留；只关闭入口和节点读取。

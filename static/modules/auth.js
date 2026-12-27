// static/modules/auth.js
import { api } from './api.js';
import { t } from './i18n.js';

export async function login(username, password) {
  const data = await api.login(username, password);
  const token = data.access_token || data.token;
  if (!token) {
    throw new Error(t('auth_missing_token_login'));
  }
  const _dlBtn = document.getElementById('download-client-btn'); if(_dlBtn) _dlBtn.style.display='none';
  localStorage.setItem('sases_token', token);
  localStorage.setItem('sases_username', username);
  localStorage.setItem('sases_user_id', data.user_id);
  localStorage.setItem('sases_sas_id', data.sases_id || '');
  return data;
}

export async function register(username, password) {
  const data = await api.register(username, password);
  const token = data.access_token || data.token;
  if (!token) {
    throw new Error(t('auth_missing_token_register'));
  }
  const _dlBtn = document.getElementById('download-client-btn'); if(_dlBtn) _dlBtn.style.display='none';
  localStorage.setItem('sases_token', token);
  localStorage.setItem('sases_username', username);
  localStorage.setItem('sases_user_id', data.user_id);
  localStorage.setItem('sases_sas_id', data.sases_id || '');
  return data;
}

export function isLoggedIn() {
  return !!((localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || sessionStorage.getItem('sases_token'));
}

export function logout() {
  const _dlBtn2 = document.getElementById('download-client-btn'); if(_dlBtn2) _dlBtn2.style.display='flex';
  try {
    if (window.SASESNative && typeof window.SASESNative.stopBackground === 'function') {
      window.SASESNative.stopBackground();
    }
  } catch (e) {}
  ['sases_token','sases_username','sases_user_id','sases_sas_id'].forEach((k) => {
    localStorage.removeItem(k);
    sessionStorage.removeItem(k);
  });
  ['localStorage','sessionStorage'].forEach((storeName) => {
    try {
      const store = window[storeName];
      Object.keys(store).filter((k) => k.startsWith('sases_offline_v1:')).forEach((k) => store.removeItem(k));
    } catch (e) {}
  });
  window.location.href = '/static/login.html';
}

export function getToken() {
  return (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || sessionStorage.getItem('sases_token') || '';
}

export function getSasesId() {
  return (localStorage.getItem('sases_sas_id') || sessionStorage.getItem('sases_sas_id')) || sessionStorage.getItem('sases_sas_id') || '';
}
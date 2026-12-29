// 산업군 화면 주소. 이름에 공백이 있어 인코딩 필요
export const sectorPath = (name) => `/sectors/${encodeURIComponent(name)}`

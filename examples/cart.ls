let 单价 = 30;
let 运费 = 8;
var 数量 = 2;

derive 小计 = 单价 * 数量;
derive 应付 = 小计 + 运费;

print(应付);
数量 = 4;
print(应付);

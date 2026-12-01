// Формат питання: ["питання",["ПРАВИЛЬНА","хибна","хибна","хибна"],"пояснення","ключ знака (необов'язково)"]
// Правильна відповідь завжди перша — порядок перемішується у застосунку.
// ПЕРЕД ПУБЛІКАЦІЄЮ кожне питання має звірити людина з чинною редакцією ПДР України.
window.QUESTIONS=[];
window.G=function(topic,list){list.forEach(x=>{if(window.QUESTIONS.some(y=>y.q===x[0]))return;
 window.QUESTIONS.push({t:topic,q:x[0],o:x[1],e:x[2],img:x[3]&&window.signImg?window.signImg(x[3]):''})})};

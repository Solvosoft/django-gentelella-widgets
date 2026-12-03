function decore_select2 (data) {
    // We only really care if there is an element to pull classes from
    if (!data.element) {
      return data.text;
    }
    var $element = $(data.element);
    var $wrapper = $('<span></span>');
    $wrapper.addClass($element[0].className);
    $wrapper.text(data.text);
    return $wrapper;
}

function decore_img_select2 (data) {
  if(!data.url && data.text){
      return $('<span></span>').text(data.text);
  }
  if (!data.url) {
    return "";
  }
  let img_width = "2em";   let img_height="2em;";
  if(data.img_width != undefined){img_width=data.img_width;}
  if(data.img_height != undefined){ img_height=data.img_height; }
  // As text and attributes: the names come from users.
  var $state = $('<span></span>').append(
      $('<img class="img-flag">').css({width: img_width, height: String(img_height).replace(';', '')}).attr('src', data.url),
      document.createTextNode(' ' + data.text));
  return $state;
};

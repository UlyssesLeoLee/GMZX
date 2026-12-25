import 'package:flutter_test/flutter_test.dart';
import 'package:echo_front/online/frame_contract.dart';

Map<String, dynamic> skeleton(List<String> fields) =>
    <String, dynamic>{for (final key in fields) key: null};

void main(){
  test('outbound frame projection drops unexpected fields at every nesting level',(){
    final frame=skeleton(frameFields);
    frame['tick']=12;
    frame['phase']='fighting';
    frame['me']=skeleton(playerFields)..['id']=1..['name']='甲'
      ..['pos']=<String,dynamic>{'x':2.0,'y':3.0,'z':99.0,'secret':'me'}
      ..['secret']='token-me'..['seq']=7;
    frame['allies']=[skeleton(playerFields)..['id']=2..['secret']='token-ally'];
    frame['enemies']=[skeleton(lastSeenFields)..['id']=3
      ..['pos']=<String,dynamic>{'x':15.0,'y':6.0,'secret':'seen'}
      ..['secret']='token-enemy'];
    frame['units']=[skeleton(unitFields)..['id']=10000..['kind']='core'
      ..['pos']=<String,dynamic>{'x':19.0,'y':6.0}..['next_attack']=3];
    frame['scoreboard']=[skeleton(scoreFields)..['id']=1..['secret']='score'];
    frame['altar']=<String,dynamic>{'x':10.0,'y':6.0,'secret':'altar'};
    final packet=<String,dynamic>{
      'type':'frame','data':frame,
      'hidden_enemies':[{'id':99,'pos':{'x':19.0,'y':6.0}}],
    };
    final out=projectPacket(packet);
    expect(out.keys.toSet(),{'type','data'});
    final clean=out['data'] as Map<String,dynamic>;
    expect(clean.keys.toSet(),frameFields.toSet());
    expect((clean['me'] as Map).keys.toSet(),playerFields.toSet());
    expect(((clean['me'] as Map)['pos'] as Map).keys.toSet(),pointFields.toSet());
    expect((clean['allies'] as List).first.keys.toSet(),playerFields.toSet());
    expect((clean['enemies'] as List).first.keys.toSet(),lastSeenFields.toSet());
    expect((clean['units'] as List).first.keys.toSet(),unitFields.toSet());
    expect((clean['scoreboard'] as List).first.keys.toSet(),scoreFields.toSet());
    expect(out.toString(),isNot(contains('token')));
    expect(out.toString(),isNot(contains('hidden_enemies')));
  });

  test('echoes, events and welcome stay within their own contracts',(){
    final echo=skeleton(echoFields)..['kind']='hero'..['target_id']=7..['secret']='leak';
    final echoes=projectPacket(<String,dynamic>{
      'type':'echoes','seq':4,'returns':[echo],'extra':true,
    });
    expect(echoes.keys.toSet(),{'type','seq','returns'});
    expect((echoes['returns'] as List).first.keys.toSet(),echoFields.toSet());
    final event=projectPacket(<String,dynamic>{
      'type':'event','data':skeleton(eventFields)..['cue']='miss'..['secret']='leak',
    });
    expect(event.keys.toSet(),{'type','data'});
    expect((event['data'] as Map).keys.toSet(),eventFields.toSet());
    final welcome=projectPacket(skeleton(welcomeFields)
      ..['type']='welcome'..['player_id']=1..['resume_token']='t'
      ..['secret']='leak');
    expect(welcome.keys.toSet(),welcomeFields.toSet());
    expect(welcome['secret'],isNull);
  });
}

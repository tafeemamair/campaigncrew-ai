import json
import os
import unittest
from unittest.mock import patch
from uuid import uuid4
from backend.band import BandCommunication, BandResponseError, decode_handoff, message_rows, AGENTS, ROOM
from backend.band_reconcile import reconcile_page
from backend.models import Message
from test_integrations import ENV, BandFixture


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,ENV,clear=True); self.env.start(); self.addCleanup(self.env.stop)
        self.message=Message.create(str(uuid4()),'visual','copy','concept',{'headline':'Synthetic test concept'})
        self.remote=str(uuid4())
        self.row={'id':self.remote,'sender_id':AGENTS['visual'][0],'sender_type':'Agent','chat_room_id':ROOM,'message_type':'text','content':'@[['+AGENTS['copy'][0]+']] '+json.dumps(self.message.to_dict()),'metadata':{'mentions':[{'id':AGENTS['copy'][0],'kind':'mention'}]}}

    def decode(self,row):
        return decode_handoff(row,self.remote,ROOM,AGENTS,'visual','copy')

    def test_documented_normalized_token(self):
        self.assertEqual(self.decode(self.row),self.message)

    def test_identity_diagnostics_missing_and_wrong_fields(self):
        row=dict(self.row)
        del row['chat_room_id']
        row['sender_id']='private-unexpected-value'
        row['sender_type']=None
        with self.assertRaises(BandResponseError) as caught:
            self.decode(row)
        fields=caught.exception.fields
        self.assertEqual({f['field'] for f in fields},{'chat_room_id','sender_id','sender_type'})
        self.assertEqual({f['field']:f['observed_type'] for f in fields},{'chat_room_id':'missing','sender_id':'str','sender_type':'NoneType'})
        self.assertNotIn('private-unexpected-value',json.dumps(caught.exception.diagnostics()))

    def test_each_identity_check_fails_closed(self):
        for field,value in (('id',str(uuid4())),('sender_id',str(uuid4())),('chat_room_id',str(uuid4())),('message_type','event'),('sender_type','User')):
            with self.subTest(field=field),self.assertRaises(BandResponseError) as caught:
                self.decode({**self.row,field:value})
            self.assertEqual(caught.exception.fields[0]['field'],field)

    def test_room_scope_missing_only_with_bound_context(self):
        from backend.band import RoomRetrieval, BASE_URL
        row=dict(self.row); del row['chat_room_id']
        response={'data':[row]}
        context=RoomRetrieval(response,ROOM,'copy',AGENTS['copy'][0],f'{BASE_URL}/agent/chats/{ROOM}/messages?status=all&limit=50&sort_order=desc','GET',1)
        with self.assertRaises(BandResponseError): self.decode(row)
        self.assertEqual(decode_handoff(row,self.remote,ROOM,AGENTS,'visual','copy',retrieval=context),self.message)
        self.assertNotIn('chat_room_id',row)
        original={'remote_id':self.remote,'message_id':self.message.message_id,'campaign_id':self.message.campaign_id}
        self.assertEqual(reconcile_page(response,original,retrieval=context)['room_identity_source'],'room_scoped_request')

    def test_room_context_rejects_wrong_or_detached_provenance(self):
        from dataclasses import replace
        from backend.band import RoomRetrieval, BASE_URL
        row=dict(self.row); del row['chat_room_id']
        context=RoomRetrieval({'data':[row]},ROOM,'copy',AGENTS['copy'][0],f'{BASE_URL}/agent/chats/{ROOM}/messages?limit=50&sort_order=desc','GET',1)
        for changes in ({'method':'POST'},{'url':context.url.replace('app.band.ai','example.invalid')},{'url':context.url.replace(ROOM,str(uuid4()))},{'room_id':str(uuid4())},{'recipient':'visual'},{'agent_id':AGENTS['visual'][0]},{'response':{'data':[dict(row)]}},{'request_index':0}):
            with self.subTest(changes=changes),self.assertRaisesRegex(BandResponseError,'retrieval_room_context'):
                decode_handoff(row,self.remote,ROOM,AGENTS,'visual','copy',retrieval=replace(context,**changes))

    def test_room_payload_explicit_null_malformed_conflict_rejected(self):
        from backend.band import RoomRetrieval, BASE_URL
        for value in (None,123,'not-uuid',str(uuid4())):
            row={**self.row,'chat_room_id':value}
            context=RoomRetrieval({'data':[row]},ROOM,'copy',AGENTS['copy'][0],f'{BASE_URL}/agent/chats/{ROOM}/messages?limit=50&sort_order=desc','GET',1)
            with self.subTest(value=value),self.assertRaises(BandResponseError) as caught:
                decode_handoff(row,self.remote,ROOM,AGENTS,'visual','copy',retrieval=context)
            self.assertEqual(caught.exception.fields[0]['field'],'chat_room_id')

    def test_room_present_exact_and_invalid_configuration(self):
        from backend.band import RoomRetrieval, BASE_URL
        context=RoomRetrieval({'data':[self.row]},ROOM,'copy',AGENTS['copy'][0],f'{BASE_URL}/agent/chats/{ROOM}/messages?limit=50&sort_order=desc','GET',1)
        self.assertEqual(decode_handoff(self.row,self.remote,ROOM,AGENTS,'visual','copy',retrieval=context),self.message)
        with self.assertRaisesRegex(BandResponseError,'retrieval_room_configuration'):
            decode_handoff(self.row,self.remote,'invalid',AGENTS,'visual','copy')

    def test_room_reconciliation_one_get_missing_room(self):
        import tempfile
        from pathlib import Path
        from backend import band_reconcile
        row=dict(self.row); del row['chat_room_id']
        calls=[]
        class Transport:
            def request(self,method,url,key,body,timeout):
                calls.append((method,url,key,timeout)); return {'data':[row]}
        original={'remote_id':self.remote,'message_id':self.message.message_id,'campaign_id':self.message.campaign_id}
        with tempfile.TemporaryDirectory() as directory:
            diagnostic=Path(directory)/'diag.jsonl'; output=Path(directory)/'room.jsonl'
            diagnostic.write_text(json.dumps({'event':'reconciliation_failed','stage':'retrieval_message_identity','fields':[{'field':'chat_room_id','reason':'missing'}]})+'\n')
            before=diagnostic.read_bytes()
            with patch.object(band_reconcile,'DIAGNOSTIC',diagnostic),patch.object(band_reconcile,'ROOM_RESULT',output),patch.object(band_reconcile,'read_original',return_value=original),patch.object(band_reconcile,'load_band_credentials'),patch.object(band_reconcile,'BandCommunication',side_effect=lambda **kwargs: BandCommunication(transport=Transport(),**kwargs)):
                self.assertEqual(band_reconcile.execute_once(room_reconciliation=True),0)
                with self.assertRaises(FileExistsError): band_reconcile.execute_once(room_reconciliation=True)
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0],('GET',f'https://app.band.ai/api/v1/agent/chats/{ROOM}/messages?status=all&limit=50&sort_order=desc',ENV['BAND_COPY_API_KEY'],10))
            self.assertEqual(diagnostic.read_bytes(),before)
            self.assertEqual(json.loads(output.read_text().splitlines()[-1])['room_identity_source'],'room_scoped_request')

    def test_wrong_mention_or_reference(self):
        for mention in ({'id':AGENTS['visual'][0],'kind':'mention'},{'id':AGENTS['copy'][0],'kind':'reference'}):
            with self.subTest(mention=mention), self.assertRaisesRegex(BandResponseError,'retrieval_mention_routing'):
                self.decode({**self.row,'metadata':{'mentions':[mention]}})

    def test_malformed_response(self):
        for response in (None,[],{}, {'data':None},{'data':{}},{'data':['bad']}):
            with self.subTest(response=response),self.assertRaises(BandResponseError): message_rows(response)

    def test_content_schema_and_envelope(self):
        for content in (None,'@[['+AGENTS['copy'][0]+']] malformed','@[['+AGENTS['copy'][0]+']] []'):
            with self.subTest(content=content),self.assertRaises(BandResponseError): self.decode({**self.row,'content':content})

    def test_reconciliation_read_only_validation(self):
        original={'remote_id':self.remote,'message_id':self.message.message_id,'campaign_id':self.message.campaign_id}
        self.assertEqual(reconcile_page({'data':[self.row]},original)['event'],'retrieval_correlated')
        self.assertEqual(reconcile_page({'data':[]},original)['event'],'target_not_uniquely_observed')
        with self.assertRaisesRegex(BandResponseError,'reconciliation_envelope_mismatch'):
            reconcile_page({'data':[self.row]},{**original,'message_id':'wrong'})

    def test_reconciliation_executes_one_get_and_never_replays(self):
        import tempfile
        from pathlib import Path
        from backend import band_reconcile
        original={'remote_id':self.remote,'message_id':self.message.message_id,'campaign_id':self.message.campaign_id}
        calls=[]
        row=self.row
        class Transport:
            def request(self,method,url,key,body,timeout):
                calls.append((method,url,timeout))
                return {'data':[row]}
        with tempfile.TemporaryDirectory() as directory:
            result=Path(directory)/'reconcile.jsonl'
            with patch.object(band_reconcile,'RESULT',result),patch.object(band_reconcile,'read_original',return_value=original),patch.object(band_reconcile,'load_band_credentials'),patch.object(band_reconcile,'BandCommunication',side_effect=lambda **kwargs: BandCommunication(transport=Transport(),**kwargs)):
                self.assertEqual(band_reconcile.execute_once(),0)
                with self.assertRaises(FileExistsError): band_reconcile.execute_once()
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0][0],'GET')
            self.assertEqual(calls[0][2],10)
            self.assertIn('status=all',calls[0][1])

    def test_diagnostic_one_read_preserves_previous_record(self):
        import tempfile
        from pathlib import Path
        from backend import band_reconcile
        original={'remote_id':self.remote,'message_id':self.message.message_id,'campaign_id':self.message.campaign_id}
        calls=[]
        row={**self.row,'chat_room_id':None}
        class Transport:
            def request(self,method,url,key,body,timeout):
                calls.append(method)
                return {'data':[row]}
        with tempfile.TemporaryDirectory() as directory:
            prior=Path(directory)/'prior.jsonl'; diagnostic=Path(directory)/'diagnostic.jsonl'
            prior.write_text(json.dumps({'event':'reconciliation_failed','stage':'retrieval_message_identity'})+'\n')
            before=prior.read_bytes()
            with patch.object(band_reconcile,'RESULT',prior),patch.object(band_reconcile,'DIAGNOSTIC',diagnostic),patch.object(band_reconcile,'read_original',return_value=original),patch.object(band_reconcile,'load_band_credentials'),patch.object(band_reconcile,'BandCommunication',side_effect=lambda **kwargs: BandCommunication(transport=Transport(),**kwargs)):
                self.assertEqual(band_reconcile.execute_once(diagnostic=True),1)
                with self.assertRaises(FileExistsError): band_reconcile.execute_once(diagnostic=True)
            self.assertEqual(calls,['GET'])
            self.assertEqual(prior.read_bytes(),before)
            last=json.loads(diagnostic.read_text().splitlines()[-1])
            self.assertEqual(last['fields'][0]['field'],'chat_room_id')

    def test_normalized_roundtrip(self):
        class Normalized(BandFixture):
            def request(self, method,url,key,body,timeout):
                result=super().request(method,url,key,body,timeout)
                if method=='GET' and 'messages?' in url:
                    for row in result['data']:
                        role=next(r for r,d in AGENTS.items() if row['content'].startswith('@'+d[1]+' '))
                        row['content']=row['content'].replace('@'+AGENTS[role][1],'@[['+AGENTS[role][0]+']]',1)
                        row['metadata']={'mentions':[{'id':AGENTS[role][0],'kind':'mention'}]}
                return result
        from backend.band_smoke import smoke
        self.assertTrue(smoke(BandCommunication(transport=Normalized())))

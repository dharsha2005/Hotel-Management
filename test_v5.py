import unittest
from hotel_v5 import Hotel,reply

class Tests(unittest.TestCase):
    def setUp(self):
        self.rooms=[dict(room=f*100+i,floor=f,type=['single','single','double','double','family'][i-1],occupied_by=None,clean=True,cleaner_inside=False) for f in range(1,5) for i in range(1,6)]
        self.posts=[]
        self.events=[]
        def api(path,body=None):
            if body:
                self.posts.append((path,body))
            start=int(path.split('=')[-1]) if '=' in path else 0
            batch=self.events[start:start+50]
            return dict(hotel_time='08:00',rooms=self.rooms,events=batch,next=start+len(batch))
        self.h=Hotel(api)
        self.h.log=lambda *a:None
        self.s=self.h.s

    def event(self,kind,**d):
        self.events.append(dict(type=kind,data=d,occurred_at='08:00'))

    def arrive(self,k,size='single',**extra):
        self.event('booking.created',booking_id=k,room_type=size,**extra)
        self.event('guest.arrived',booking_id=k)

    def tick(self):
        self.h.events()
        self.h.refresh()
        self.h.messages()
        self.h.inspect()
        self.h.allocate()
        self.h.jobs()

    def test_full(self):
        for i,r in enumerate(self.rooms):
            self.arrive(i,r['type'],step_free=i<5)
        self.tick()
        self.tick()
        self.assertEqual(len(set(self.s['assigned'].values())),20)
        self.assertEqual(len(self.posts),20)

    def test_access(self):
        self.arrive(1,'family',step_free=True)
        self.rooms[4]['occupied_by']='other'
        self.tick()
        self.assertFalse(self.posts)

    def test_changes(self):
        self.arrive(1)
        self.event('booking.changed',booking_id=1,changes=dict(comment='Third floor',room_type='family'))
        self.tick()
        self.assertEqual(self.s['assigned']['1'],'305')

    def test_pages(self):
        for i in range(55):
            self.arrive(i)
            self.event('booking.cancelled',booking_id=i)
        self.tick()
        self.assertEqual(self.s['after'],165)
        self.assertFalse(self.posts)

    def test_clean(self):
        for r in self.rooms[:4]:
            r['clean']=False
        self.rooms[0]['occupied_by']='other'
        self.tick()
        self.tick()
        self.assertEqual(self.posts,[('clean',{'room':102}),('clean',{'room':103})])

    def test_checkout(self):
        self.arrive(1)
        self.tick()
        n=int(self.s['assigned']['1'])
        self.event('guest.checked_out',booking_id=1,room=n)
        next(r for r in self.rooms if r['room']==n)['clean']=False
        self.tick()
        self.assertEqual(self.posts[-1],('clean',{'room':n}))

    def test_reply(self):
        self.event('booking.created',booking_id='A',room=101)
        self.event('message.received',message_id=1,booking_id='A',text='Socket sparking. I want my money back.')
        self.tick()
        self.tick()
        self.assertEqual(len(self.posts),2)
        self.assertTrue(self.posts[0][1]['escalate'])
        self.assertEqual(self.posts[1],('repair',{'room':101}))

    def test_topics(self):
        for t,k in [('Loud music','noise'),('I lost my bag','lost_property'),('Early check-in','early_checkin'),('Running late','late_arrival'),('Breakfast?','question')]:
            self.assertEqual(reply(t)['topics'],[k])
            self.assertFalse(reply(t)['escalate'])

    def test_repairs(self):
        self.h.command('repair 102 204')
        self.tick()
        self.tick()
        self.assertEqual(len(self.posts),1)
        self.event('repair.finished',room=102)
        self.tick()
        self.assertEqual(self.posts[-1],('repair',{'room':204}))

    def test_notice(self):
        self.event('notice',text='Avoid 105 by 10:00')
        self.h.command('block 105')
        self.arrive(1,'family')
        self.tick()
        self.assertNotEqual(self.s['assigned']['1'],'105')
        self.assertIn('10:00',self.s['notice'])

    def test_inspection(self):
        self.event('notice',text='A safety inspector is coming. Rooms 103 and 303 must be empty and clean at 17:11 and stay that way for one hour. Guests in those rooms need to be moved.')
        self.event('booking.created',booking_id='B3',room_type='double',step_free=True)
        self.rooms[2]['occupied_by']='B3'
        self.rooms[12]['clean']=False
        self.tick()
        self.assertEqual(self.s['assigned']['B3'],'104')
        self.assertIn(('clean',{'room':303}),self.posts)
        self.rooms[2].update(clean=False,occupied_by=None)
        self.rooms[3]['occupied_by']='B3'
        self.tick()
        self.assertIn(('clean',{'room':103}),self.posts)
        self.assertEqual(self.s['hold'],{'103':1091,'303':1091})
        self.s['now']=1091
        self.h.inspect()
        self.assertFalse(self.s['hold'])

    def test_clock_guard(self):
        self.s['now']=1298
        with self.assertRaises(SystemExit):
            self.tick()

    def test_no_ghost(self):
        def missing(path,body):
            raise RuntimeError("reply HTTP 404")
        self.h.api=missing
        self.h.event(dict(type='message.received',data=dict(booking_id='B',message_id='M103',text='late arrival')))
        self.h.messages()
        self.assertFalse(self.s['messages'])

    def test_missing(self):
        for i in range(6):
            self.event('guest.arrived',booking_id='B'+str(i))
        self.tick()
        self.assertEqual(len(set(self.s['assigned'].values())),6)

    def test_report(self):
        original=self.h.api
        self.h.api=lambda *args:dict(hotel_time='08:00',bookings=[],arrivals=[dict(booking_id='B1',room_type='family',step_free=True)])
        self.h.report()
        self.h.api=original
        self.event('guest.arrived',booking_id='B1')
        self.tick()
        self.assertEqual(self.s['assigned']['B1'],'105')

    def test_spanish(self):
        self.assertEqual(reply('La ducha no funciona, sale muy poca agua.')['topics'],['room_problem'])
        self.assertEqual(reply('There is a burning smell coming from the power socket by my bed.')['topics'],['safety','room_problem'])
        self.assertEqual(reply('I left my jacket in the breakfast area')['topics'],['lost_property'])

    def test_duplicate_reply(self):
        self.h.event(dict(type='message.received',data=dict(booking_id='B',message_id='M103',text='late arrival')))
        def conflict(*a):
            raise RuntimeError('HTTP 409 This message already has a reply.')
        self.h.api=conflict
        self.h.messages()
        self.assertFalse(self.s['messages'])

    def test_floor_range(self):
        from hotel_v5 import cost
        b=dict(room_type='single',comment='floor 3 or higher')
        self.assertLess(cost(b,self.rooms[15]),cost(b,self.rooms[5]))
        b['comment']='nothing above the second floor please'
        self.assertLess(cost(b,self.rooms[0]),cost(b,self.rooms[10]))

    def test_paginated_practice(self):
        old=self.h.api
        def pages(path,body=None):
            if not path.startswith('bookings'):
                return old(path,body)
            page=int(path.partition('=')[2] or 1)
            bookings=[[dict(booking_id=f'S{i}',room_type='single',status='staying') for i in range(8)],
                      [dict(booking_id='X',room_type='single',comment='My sister is joining me now, so we need a bigger bed than I booked.')],
                      [dict(booking_id='M',room_type='family'),dict(booking_id='C',room_type='double',comment='My father uses a wheelchair.')]]
            return dict(page=page,pages=3,bookings=bookings[page-1],hotel_time='08:00')
        self.h.api=pages
        self.h.report()
        for k in 'XMC':
            self.event('guest.arrived',booking_id=k)
            self.tick()
        self.assertEqual(len(self.s['bookings']),11)
        self.assertIn(self.s['assigned']['X'][-1],'34')
        self.assertTrue(self.s['assigned']['M'].endswith('5'))
        self.assertTrue(self.s['assigned']['C'].startswith('1'))

    def test_access_never_relaxed(self):
        self.arrive('a','double',comment='My father uses a wheelchair.')
        for r in self.rooms[:5]:
            r['occupied_by']='other'
        self.tick()
        self.s['now']+=20
        self.h.allocate()
        self.assertFalse(self.posts)

    def test_partial_report(self):
        self.h.api=lambda *a:dict(page=1,pages=4,bookings=[dict(booking_id='A',room_type='double')])
        self.h.report()
        self.assertFalse(self.h.complete)

    def test_no_downgrade(self):
        self.arrive(1,'family')
        for r in self.rooms:
            if r['type']=='family':
                r['occupied_by']='other'
        self.tick()
        self.assertFalse(self.posts)
